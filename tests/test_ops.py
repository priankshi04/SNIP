"""
Phase H - System health (FR-OPS1, FR-OPS2) and link.spike alerts (PRD sections 7, 16).

The health tests feed the service the same JSON the RabbitMQ management API returns, so they need no broker; one test
asks the real broker. The spike tests use the real Redis (database 15) and a frozen clock.
"""
import json
import time
from datetime import datetime, timezone

import pytest

from conftest import new_workspace

from app.core.config import settings
from app.core.redis_client import get_redis
from app.jobs import ops_monitor
from app.messaging import click_writer
from app.messaging.envelope import make_envelope
from app.messaging.event_workers import handle_event
from app.messaging.topology import NOTIFY_QUEUE
from app.services import health_service, spike_service

NOW = 1_800_000_000.0                                        # a fixed "now" for every time rule


def q(name, ready=0, unacked=0, consumers=0, publish=0.0, ack=0.0):
    return {"name": name, "messages_ready": ready, "messages_unacknowledged": unacked, "messages": ready + unacked,
            "consumers": consumers, "message_stats": {"publish_details": {"rate": publish}, "ack_details": {"rate": ack}}}


def healthy():
    return [
        q("clicks.write", ready=12, consumers=1, publish=250.0, ack=248.5),
        q("email.send", consumers=1), q("notify.inapp", consumers=1), q("audit.write", consumers=1),
        q("sessions.revoke", consumers=1), q("reports.build", consumers=1),
        q("email.send.retry.10s"), q("clicks.write.dlq"), q("email.dlq"), q("reports.build.dlq"),
    ]


@pytest.fixture()
def fake_rabbit(monkeypatch):
    state = {"queues": healthy()}
    monkeypatch.setattr(health_service, "fetch_queues", lambda: state["queues"])
    return state


def sample(t, **depths):
    return {"t": t, "q": depths}


#  what the page shows

class TestSnapshot:
    def test_rates_consumers_and_every_queue(self, fake_rabbit):
        snap = health_service.snapshot(NOW)
        assert snap["available"] is True
        assert snap["totals"] == {"in_rate": 250.0, "ack_rate": 248.5, "consumers": 6, "dead_letters": 0, "backlog": 12}
        names = [r["name"] for r in snap["queues"]]
        assert names[:6] == ["clicks.write", "email.send", "notify.inapp", "audit.write", "sessions.revoke", "reports.build"]
        assert {"email.send.retry.10s", "clicks.write.dlq"} <= set(names)
        clicks = snap["queues"][0]
        assert (clicks["kind"], clicks["ready"], clicks["unacked"], clicks["consumers"], clicks["state"]) == ("work", 12, 0, 1, "ok")
        assert clicks["in_rate"] == 250.0 and clicks["ack_rate"] == 248.5 and clicks["dlq"] == 0
        assert snap["warnings"] == []

    def test_a_dead_letter_is_a_warning_and_counts_in_the_totals(self, fake_rabbit):
        fake_rabbit["queues"][-1] = q("reports.build.dlq", ready=2)
        snap = health_service.snapshot(NOW)
        assert snap["totals"]["dead_letters"] == 2
        dlq = next(r for r in snap["queues"] if r["name"] == "reports.build.dlq")
        assert dlq["state"] == "warning" and dlq["reasons"] == ["dead letters"]
        reports = next(r for r in snap["queues"] if r["name"] == "reports.build")
        assert reports["dlq"] == 2
        assert [(a["queue"], a["kind"]) for a in snap["warnings"]] == [("reports.build.dlq", "dlq")]

    def test_messages_waiting_with_no_worker_is_shown_but_not_alerted(self, fake_rabbit):
        fake_rabbit["queues"][0] = q("clicks.write", ready=40, consumers=0)
        snap = health_service.snapshot(NOW)
        assert snap["queues"][0]["state"] == "warning" and snap["queues"][0]["reasons"] == ["no workers online"]
        assert snap["warnings"] == []                                      # FR-OPS2 names only dead letters and growth

    def test_retry_queues_do_not_count_as_backlog(self, fake_rabbit):
        fake_rabbit["queues"].append(q("email.send.retry.1m", ready=7))
        assert health_service.snapshot(NOW)["totals"]["backlog"] == 12

    def test_the_depth_chart_comes_from_stored_samples(self, fake_rabbit):
        health_service.record_sample(health_service._rows(fake_rabbit["queues"]), NOW - 60, force=True)
        health_service.record_sample(health_service._rows(fake_rabbit["queues"]), NOW - 30, force=True)
        series = health_service.snapshot(NOW)["depth_series"]
        assert [round(NOW - s["t"]) for s in series] == [60, 30, 0] and {s["ready"] for s in series} == {12}

    def test_samples_are_kept_every_fifteen_seconds_not_every_request(self, fake_rabbit):
        rows = health_service._rows(fake_rabbit["queues"])
        assert health_service.record_sample(rows, NOW) is True
        assert health_service.record_sample(rows, NOW + 2) is False
        assert health_service.record_sample(rows, NOW + 16) is True
        assert len(health_service.samples()) == 2



#  "a queue depth growing for 5 minutes"

class TestGrowth:
    def steady(self, start=0, step=10, minutes=6, every=15):
        return [sample(NOW - minutes * 60 + i * every, **{"clicks.write": start + i * step})
                for i in range(minutes * 60 // every + 1)]

    def test_six_minutes_of_only_growth_is_a_warning(self):
        assert health_service.is_growing(self.steady(), "clicks.write", NOW) is True

    def test_a_dip_anywhere_in_the_window_clears_it(self):
        history = self.steady()
        history[10]["q"]["clicks.write"] = 0
        assert health_service.is_growing(history, "clicks.write", NOW) is False

    def test_a_flat_queue_is_not_growing(self):
        assert health_service.is_growing(self.steady(start=50, step=0), "clicks.write", NOW) is False

    def test_less_than_five_minutes_of_history_says_nothing(self):
        assert health_service.is_growing(self.steady(minutes=3), "clicks.write", NOW) is False
        assert health_service.is_growing([], "clicks.write", NOW) is False

    def test_a_growing_queue_makes_an_alertable_warning(self, fake_rabbit):
        rows = health_service._rows(fake_rabbit["queues"])
        alerts = health_service.evaluate(rows, self.steady(), NOW)
        assert [(a["queue"], a["kind"]) for a in alerts] == [("clicks.write", "growing")]
        assert rows[0]["state"] == "warning" and rows[0]["reasons"] == ["growing for 5 min"]



# the page's API

class TestEndpoint:
    def test_admin_gets_the_snapshot(self, acme, fake_rabbit):
        r = acme.admin.get("/admin/system-health")
        assert r.status_code == 200
        body = r.json()
        assert body["available"] and body["totals"]["consumers"] == 6 and len(body["queues"]) == 10

    def test_everyone_else_is_refused(self, acme, fake_rabbit):
        for role in ("COORDINATOR", "MEMBER", "VIEWER"):
            user = acme.add_user(role.lower(), role)
            assert user["client"].get("/admin/system-health").status_code == 403

    def test_if_rabbitmq_cannot_be_asked_the_page_says_so(self, acme, monkeypatch):
        def down():
            raise health_service.HealthUnavailable("ConnectError: refused")
        monkeypatch.setattr(health_service, "fetch_queues", down)
        body = acme.admin.get("/admin/system-health").json()
        assert body["available"] is False and "refused" in body["error"] and body["queues"] == []

    def test_the_real_broker_answers(self, acme, clean_queues):
        rows = health_service._rows(health_service.fetch_queues())
        by = {r["name"]: r for r in rows}
        assert by["clicks.write"]["kind"] == "work" and by["clicks.write.dlq"]["kind"] == "dead-letter"
        assert by["email.send.retry.10m"]["kind"] == "retry" and by["reports.build.retry.30s"]["kind"] == "retry"
        assert by["clicks.write"]["dlq"] == 0



#  Admins are told, once

class TestAdminAlerts:
    def _events(self, su, kind="system.alert"):
        cur = su.cursor()
        cur.execute("SELECT payload FROM outbox WHERE type = %s ORDER BY id", (kind,))
        return [r[0] for r in cur.fetchall()]

    def test_a_dead_letter_notifies_every_admin_of_every_company_once_an_hour(self, acme, su, fake_rabbit, tenant_factory):
        globex = tenant_factory("globex.in")
        coord = acme.add_user("arun", "COORDINATOR")
        fake_rabbit["queues"][-1] = q("reports.build.dlq", ready=1)

        assert ops_monitor.run_once(NOW)["alerts"] == 1
        assert ops_monitor.run_once(NOW + 60)["alerts"] == 0               # the cooldown keeps it to one

        events = self._events(su)
        assert len(events) == 2                                           # one per company, each with its own Admins
        for env in events:
            assert env["payload"]["queue"] == "reports.build.dlq" and env["payload"]["kind"] == "dlq"
            handle_event(env, [NOTIFY_QUEUE])
        a = acme.admin.get("/notifications").json()
        assert a["total"] == 1 and a["items"][0]["title"] == "System warning: reports.build.dlq"
        assert a["items"][0]["link"] == "/admin/system-health"
        assert globex.admin.get("/notifications").json()["total"] == 1
        assert coord["client"].get("/notifications").json()["total"] == 0   # only Admins are told

    def test_a_healthy_system_sends_nothing(self, acme, su, fake_rabbit):
        assert ops_monitor.run_once(NOW) == {"sampled": True, "alerts": 0, "spikes": 0, "limited": 0}
        assert self._events(su) == []

    def test_if_rabbitmq_is_down_the_monitor_keeps_going(self, acme, monkeypatch):
        monkeypatch.setattr(health_service, "fetch_queues",
                            lambda: (_ for _ in ()).throw(health_service.HealthUnavailable("down")))
        assert ops_monitor.run_once(NOW)["sampled"] is False



# link.spike

@pytest.fixture()
def team(acme):
    coord = acme.add_user("arun", "COORDINATOR")
    meena = acme.add_user("meena", "MEMBER")
    ravi = acme.add_user("ravi", "MEMBER")
    ws = new_workspace(coord, "Diwali", [(meena, "MEMBER"), (ravi, "MEMBER")])
    link = meena["client"].post("/links", json={"workspace_id": ws, "destination_url": "https://example.com/a",
                                                "custom_alias": "diwali-mix"}).json()
    return {"acme": acme, "coord": coord, "meena": meena, "ravi": ravi, "link": link}


def minute_of(ts):
    return int(ts // 60)


def put_counts(link, per_minute: dict[int, int]):
    """Write per-minute click counters straight into Redis, the way the click writer does."""
    for minute, n in per_minute.items():
        spike_service.count_clicks([(link["id"], link["tenant_id"], minute * 60 + 1)] * n)


def spike_events(su):
    cur = su.cursor()
    cur.execute("SELECT payload FROM outbox WHERE type = 'link.spike' ORDER BY id")
    return [r[0] for r in cur.fetchall()]


def run_detect(now):
    from app.database.connection import SessionLocal
    db = SessionLocal()
    db.info["user_role"] = "SYSTEM"
    try:
        return spike_service.detect(db, now)
    finally:
        db.close()


class TestSpikeDetection:
    def test_five_times_the_normal_rate_is_a_spike(self, team, su):
        m = minute_of(NOW) - 1
        put_counts(team["link"], {m - i: 20 for i in range(1, 61)})       # normal: 20 a minute for an hour
        put_counts(team["link"], {m: 400})                                # the last full minute: 400
        (p,) = run_detect(NOW)
        assert p["reason"] == "spike" and p["per_minute"] == 400 and p["normal_per_minute"] == 20.0 and p["times_normal"] == 20.0
        assert [e["payload"]["link_id"] for e in spike_events(su)] == [team["link"]["id"]]

    def test_a_busy_link_that_is_always_busy_is_not_a_spike(self, team, su):
        m = minute_of(NOW) - 1
        put_counts(team["link"], {m - i: 300 for i in range(0, 61)})
        assert run_detect(NOW) == [] and spike_events(su) == []

    def test_a_tiny_jump_is_ignored(self, team, su):
        m = minute_of(NOW) - 1
        put_counts(team["link"], {m: 40})                                 # 0 -> 40 is a big ratio but not news
        assert run_detect(NOW) == []

    def test_a_new_link_with_a_sudden_crowd_is_a_spike(self, team, su):
        put_counts(team["link"], {minute_of(NOW) - 1: 500})               # no history at all
        (p,) = run_detect(NOW)
        assert p["normal_per_minute"] == 0.0 and p["per_minute"] == 500

    def test_only_one_alert_per_hour_per_link(self, team, su):
        m = minute_of(NOW) - 1
        put_counts(team["link"], {m: 500, m + 1: 500})
        assert len(run_detect(NOW)) == 1
        assert run_detect(NOW + 60) == []
        assert len(spike_events(su)) == 1

    def test_the_current_unfinished_minute_is_not_judged(self, team, su):
        put_counts(team["link"], {minute_of(NOW): 900})
        assert run_detect(NOW) == []

    def test_the_click_writer_keeps_the_counters(self, team, su):
        now = time.time()
        envs = [make_envelope("click.recorded", team["link"]["tenant_id"], {
            "link_id": team["link"]["id"], "clicked_at": datetime.fromtimestamp(now, timezone.utc).isoformat(),
            "referrer": None, "device": "Mobile", "ip_hash": f"v{i}"}) for i in range(5)]
        assert click_writer.process_batch(envs) == 5
        assert int(get_redis().get(f"spike:n:{team['link']['id']}:{minute_of(now)}")) == 5

    def test_a_replayed_click_is_stored_once_and_a_broken_counter_never_loses_it(self, team, su, monkeypatch):
        def boom(items):
            raise RuntimeError("redis is down")
        monkeypatch.setattr(spike_service, "count_clicks", boom)
        env = make_envelope("click.recorded", team["link"]["tenant_id"], {
            "link_id": team["link"]["id"], "clicked_at": datetime.now(timezone.utc).isoformat(),
            "referrer": None, "device": "Mobile", "ip_hash": "v1"})
        assert click_writer.process_batch([env]) == 1


class TestSpikeAlerts:
    def _spike(self, team, su):
        m = minute_of(NOW) - 1
        put_counts(team["link"], {m - i: 20 for i in range(1, 61)})
        put_counts(team["link"], {m: 400})
        run_detect(NOW)
        return spike_events(su)[0]

    def test_the_owner_and_the_coordinators_are_told_nobody_else(self, team, su, outbox):
        env = self._spike(team, su)
        handle_event(env, [NOTIFY_QUEUE])
        handle_event(env, [NOTIFY_QUEUE])                                  # delivered twice: still one each
        for who in ("meena", "coord"):
            j = team[who]["client"].get("/notifications").json()
            assert j["total"] == 1, who
            assert j["items"][0]["title"] == "snip.to/diwali-mix is getting 20.0x its normal traffic"
            assert j["items"][0]["link"] == f"/links/{team['link']['id']}"
        assert team["ravi"]["client"].get("/notifications").json()["total"] == 0     # another Member in the workspace
        assert team["acme"].admin.get("/notifications").json()["total"] == 0
        for email in ("meena@acme.in", "arun@acme.in"):
            mail = [m for m in outbox.to(email) if m["template"] == "link_spike"]
            assert len(mail) == 1 and "unusual traffic" in mail[0]["subject"] and "400" in mail[0]["body"]

    def test_a_person_can_turn_the_email_off(self, team, su, outbox):
        team["meena"]["client"].put("/notifications/preferences",
                                    json={"event_type": "link.spike", "in_app": True, "email": False})
        handle_event(self._spike(team, su), [NOTIFY_QUEUE])
        assert not [m for m in outbox.to("meena@acme.in") if m["template"] == "link_spike"]
        assert [m for m in outbox.to("arun@acme.in") if m["template"] == "link_spike"]
        assert team["meena"]["client"].get("/notifications").json()["total"] == 1

    def test_a_deleted_link_just_stops_the_alert(self, team, su):
        env = self._spike(team, su)
        su.cursor().execute("DELETE FROM links")
        handle_event(env, [NOTIFY_QUEUE])
        assert team["coord"]["client"].get("/notifications").json()["total"] == 0


class TestPerCodeLimitAlert:
    def test_hitting_the_per_code_limit_alerts_the_owner_and_coordinators_once(self, team, su, client, outbox, monkeypatch):
        monkeypatch.setattr(settings, "RATE_LIMIT_REDIRECT_PER_CODE_PER_MIN", 3)
        monkeypatch.setattr(settings, "RATE_LIMIT_REDIRECT_PER_IP_PER_MIN", 1000)
        codes = [client.get("/diwali-mix").status_code for _ in range(5)]
        assert codes == [302, 302, 302, 429, 429]
        assert get_redis().scard(spike_service.LIMITED_SET) == 1             # one Redis write, however many were refused

        from app.database.connection import SessionLocal
        db = SessionLocal()
        db.info["user_role"] = "SYSTEM"
        try:
            (p,) = spike_service.collect_limited(db)
            assert spike_service.collect_limited(db) == []
        finally:
            db.close()
        assert p["reason"] == "limit" and p["per_minute"] == 3
        handle_event(spike_events(su)[0], [NOTIFY_QUEUE])
        j = team["coord"]["client"].get("/notifications").json()
        assert j["items"][0]["title"] == "snip.to/diwali-mix hit the 3 clicks per minute limit"
        mail = [m for m in outbox.to("meena@acme.in") if m["template"] == "link_spike"]
        assert len(mail) == 1 and "Too many requests" in mail[0]["body"]

    def test_the_per_ip_limit_is_not_a_spike(self, team, su, client, monkeypatch):
        monkeypatch.setattr(settings, "RATE_LIMIT_REDIRECT_PER_IP_PER_MIN", 2)
        assert [client.get("/diwali-mix").status_code for _ in range(4)] == [302, 302, 429, 429]
        assert get_redis().scard(spike_service.LIMITED_SET) == 0

    def test_the_monitor_run_picks_up_both_kinds(self, team, su, client, fake_rabbit, monkeypatch):
        monkeypatch.setattr(settings, "RATE_LIMIT_REDIRECT_PER_CODE_PER_MIN", 2)
        monkeypatch.setattr(settings, "RATE_LIMIT_REDIRECT_PER_IP_PER_MIN", 1000)
        [client.get("/diwali-mix") for _ in range(3)]
        assert ops_monitor.run_once(NOW)["limited"] == 1
