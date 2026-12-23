"""
Phase H - delayed messages with plain RabbitMQ: share.expiring one day before a share ends (FR-DJ2).

One waiting queue per wait length ("buckets": 1 day, 6 hours, 1 hour) so a long wait never blocks a short one. The
chain is tested as pure arithmetic, then through the outbox and the delay worker's decisions, then once through the
real broker with the waits shrunk (DELAY_SCALE) so it takes seconds.
"""
import time
from datetime import datetime, timedelta, timezone

import pytest

from conftest import new_workspace

from app.core.config import settings
from app.messaging import delay, delay_worker, outbox as outbox_module
from app.messaging.event_workers import handle_event
from app.messaging.topology import NOTIFY_QUEUE

DAY = 86400.0



# the arithmetic

class TestNextHop:
    @pytest.mark.parametrize("remaining,expected", [
        (30 * DAY, ("delay.share.1d", DAY)),
        (DAY, ("delay.share.1d", DAY)),
        (DAY - 1, ("delay.share.6h", 6 * 3600)),
        (7 * 3600, ("delay.share.6h", 6 * 3600)),
        (6 * 3600 - 1, ("delay.share.1h", 3600)),
        (3600, ("delay.share.1h", 3600)),
        (3599, None),
        (0, None),
        (-50, None),
    ])
    def test_it_picks_the_biggest_bucket_that_fits(self, remaining, expected):
        assert delay.next_hop(1000 + remaining, 1000) == expected

    def test_a_shrunk_scale_shrinks_every_wait(self, monkeypatch):
        monkeypatch.setattr(settings, "DELAY_SCALE", 0.001)
        assert delay.next_hop(100, 0) == ("delay.share.1d", pytest.approx(86.4))
        assert delay.next_hop(30, 0) == ("delay.share.6h", pytest.approx(21.6))
        assert delay.next_hop(4, 0) == ("delay.share.1h", pytest.approx(3.6))
        assert delay.next_hop(3, 0) is None

    @pytest.mark.parametrize("days", [0.5, 1, 1.3, 2, 7, 29.9, 30])
    def test_a_message_always_fires_within_an_hour_before_it_is_due_never_after(self, days):
        due, now, hops = DAY * days, 0.0, 0
        while (hop := delay.next_hop(due, now)) is not None:
            now += hop[1]
            hops += 1
            assert hops < 60
        assert due - 3600 < now <= due                                     # early by less than an hour, never late
        assert hops <= 40                                                  # a 30-day wait is a few dozen tiny hops

    def test_buckets_never_hold_two_different_waits(self):
        from app.messaging.topology import DELAY_TIERS
        assert [seconds for _, seconds in delay.DELAY_TIERS] == [ms // 1000 for _, ms in DELAY_TIERS]
        assert len({seconds for _, seconds in delay.DELAY_TIERS}) == 3



# the broker has the buckets

class TestTopology:
    def test_each_bucket_has_one_ttl_and_dead_letters_into_the_relay(self, broker):
        import httpx

        with httpx.Client(auth=broker["auth"], timeout=10) as http:
            for name, ms in (("delay.share.1d", 86_400_000), ("delay.share.6h", 21_600_000), ("delay.share.1h", 3_600_000)):
                args = http.get(f"{broker['base']}/queues/{broker['vhost']}/{name}").json()["arguments"]
                assert args["x-message-ttl"] == ms
                assert args["x-dead-letter-routing-key"] == "delay.relay" and args["x-dead-letter-exchange"] == ""
            relay = http.get(f"{broker['base']}/queues/{broker['vhost']}/delay.relay").json()["arguments"]
            assert relay["x-dead-letter-routing-key"] == "delay.relay.dlq"
            assert http.get(f"{broker['base']}/queues/{broker['vhost']}/delay.relay.dlq").status_code == 200



# set-up

@pytest.fixture()
def team(acme):
    coord = acme.add_user("arun", "COORDINATOR")
    meena = acme.add_user("meena", "MEMBER")
    joel = acme.add_user("joel", "VIEWER")
    ws = new_workspace(coord, "Diwali", [(meena, "MEMBER"), (joel, "VIEWER")])
    link = meena["client"].post("/links", json={"workspace_id": ws, "destination_url": "https://example.com/a",
                                                "title": "Diwali sale"}).json()
    return {"acme": acme, "coord": coord, "meena": meena, "joel": joel, "ws": ws, "link": link}


def share(team, days=30, **extra):
    ends = (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()
    r = team["meena"]["client"].post(f"/links/{team['link']['id']}/shares",
                                     json={"user_id": team["joel"]["id"], "expires_at": ends, **extra})
    assert r.status_code == 201, r.text
    return r.json()


def rows(su, kind):
    cur = su.cursor()
    cur.execute("SELECT payload, created_at FROM outbox WHERE type = %s ORDER BY id", (kind,))
    return cur.fetchall()


def delay_message(su):
    ((env, _),) = rows(su, "share.delay")
    return env



# scheduling: a share creates one delayed message

class TestScheduling:
    def test_a_share_schedules_one_notice_one_day_before_it_ends(self, team, su):
        s = share(team, days=30)
        env = delay_message(su)
        ends = datetime.fromisoformat(s["expires_at"]).timestamp()
        assert env["payload"]["due_at"] == pytest.approx(ends - DAY, abs=1)
        e = env["payload"]["event"]
        assert e["share_id"] == s["id"] and e["viewer_id"] == team["joel"]["id"] and e["sharer_id"] == team["meena"]["id"]
        assert e["short_code"] == team["link"]["short_code"] and e["title"] == "Diwali sale"
        assert env["company_id"] == team["link"]["tenant_id"]

    def test_a_share_that_ends_within_a_day_schedules_nothing(self, team, su):
        share(team, days=0.5)
        assert rows(su, "share.delay") == []
        assert len(rows(su, "link.shared")) == 1                          # the share itself still happened

    def test_a_refused_share_schedules_nothing(self, team, su):
        share(team)
        again = team["meena"]["client"].post(f"/links/{team['link']['id']}/shares", json={"user_id": team["joel"]["id"]})
        assert again.status_code == 409 and len(rows(su, "share.delay")) == 1

    def test_the_relay_starts_the_message_in_the_right_bucket(self, team, su, monkeypatch):
        sent = []
        monkeypatch.setattr(delay, "publish_to_queue", lambda task, q, env, **kw: sent.append((q, kw)))
        monkeypatch.setattr(outbox_module, "publish_event", lambda env, **kw: None)
        share(team, days=30)
        assert outbox_module.relay_once() == 2                              # link.shared and share.delay
        assert sent == [("delay.share.1d", {"expiration": None})]

    def test_a_notice_due_within_the_hour_goes_straight_to_the_relay_queue(self, team, su, monkeypatch):
        sent = []
        monkeypatch.setattr(delay, "publish_to_queue", lambda task, q, env, **kw: sent.append(q))
        env = {"event_id": "01X", "type": "share.delay", "company_id": "c", "occurred_at": "", "payload": {"due_at": 1030.0}}
        delay.schedule(env, 1000.0)
        assert sent == ["delay.relay"]



# the delay worker: hop, fire, or stay quiet

@pytest.fixture()
def hops(monkeypatch):
    sent = []
    monkeypatch.setattr(delay, "publish_to_queue", lambda task, q, env, **kw: sent.append((q, env, kw)))
    monkeypatch.setattr(delay_worker, "publish_to_dlq", lambda task, q, env, reason: sent.append(("dlq", env, reason)))
    return sent


def due(env, seconds_from_now=-5):
    return {**env, "payload": {**env["payload"], "due_at": time.time() + seconds_from_now}}


class TestDelayWorker:
    def test_a_message_that_is_not_due_goes_back_into_the_next_bucket(self, team, su, hops):
        share(team, days=30)
        assert delay_worker.handle_relay(delay_message(su)) == "hopped"
        assert [q for q, _, _ in hops] == ["delay.share.1d"] and rows(su, "share.expiring") == []

    def test_a_due_message_fires_one_share_expiring_event(self, team, su, hops):
        s = share(team)
        env = due(delay_message(su))
        assert delay_worker.handle_relay(env) == "fired"
        ((fired, _),) = rows(su, "share.expiring")
        assert fired["event_id"] == f"{env['event_id']}-due" and fired["company_id"] == env["company_id"]
        assert fired["payload"]["share_id"] == s["id"] and fired["payload"]["viewer_id"] == team["joel"]["id"]
        assert hops == []

    def test_delivered_twice_it_fires_once(self, team, su, hops):
        share(team)
        env = due(delay_message(su))
        assert [delay_worker.handle_relay(env) for _ in range(3)] == ["fired", "skipped", "skipped"]
        assert len(rows(su, "share.expiring")) == 1

    def test_a_removed_share_gets_no_notice(self, team, su, hops):
        share(team)
        assert team["meena"]["client"].delete(f"/links/{team['link']['id']}/shares/{team['joel']['id']}").status_code == 204
        delay_worker.handle_relay(due(delay_message(su)))
        assert rows(su, "share.expiring") == []

    def test_a_share_with_a_new_end_date_gets_no_stale_notice(self, team, su, hops):
        share(team)
        su.cursor().execute("UPDATE link_shares SET expires_at = expires_at + interval '10 days'")
        delay_worker.handle_relay(due(delay_message(su)))
        assert rows(su, "share.expiring") == []

    def test_an_already_expired_share_gets_no_notice(self, team, su, hops):
        share(team)
        su.cursor().execute("UPDATE link_shares SET expires_at = now() - interval '1 minute'")
        delay_worker.handle_relay(due(delay_message(su)))
        assert rows(su, "share.expiring") == []

    def test_a_deleted_link_or_a_disabled_viewer_gets_no_notice(self, team, su, hops):
        share(team)
        env = due(delay_message(su))
        cur = su.cursor()
        cur.execute("UPDATE links SET deleted_at = now()")
        delay_worker.handle_relay({**env, "event_id": "01A"})
        cur.execute("UPDATE links SET deleted_at = NULL")
        cur.execute("UPDATE users SET status = 'DISABLED' WHERE email = 'joel@acme.in'")
        delay_worker.handle_relay({**env, "event_id": "01B"})
        assert rows(su, "share.expiring") == []

    def test_a_garbage_message_is_parked_not_lost(self, team, hops):
        assert delay_worker.handle_relay({"hello": "world"}) == "failed"
        assert hops[0][0] == "dlq"



# the notice itself: in-app, to the Viewer and to the sharer

class TestNotice:
    def _fire(self, team, su, hops):
        share(team)
        delay_worker.handle_relay(due(delay_message(su)))
        return rows(su, "share.expiring")[0][0]

    def test_the_viewer_and_the_sharer_are_told_in_app_nobody_else(self, team, su, hops, outbox):
        env = self._fire(team, su, hops)
        handle_event(env, [NOTIFY_QUEUE])
        handle_event(env, [NOTIFY_QUEUE])                                   # twice: still once each
        v = team["joel"]["client"].get("/notifications").json()
        assert v["total"] == 1
        assert v["items"][0]["title"] == "Your access to Diwali sale ends tomorrow" and v["items"][0]["link"] == "/shared"
        assert "Shared by Meena Tester" in v["items"][0]["body"]
        s = team["meena"]["client"].get("/notifications").json()
        assert s["total"] == 1 and s["items"][0]["title"] == "Joel Tester's access to Diwali sale ends tomorrow"
        assert s["items"][0]["link"] == f"/links/{team['link']['id']}"
        assert team["coord"]["client"].get("/notifications").json()["total"] == 0
        assert not [m for m in outbox.to("joel@acme.in") + outbox.to("meena@acme.in") if m["template"] == "share_expiring"]

    def test_a_person_can_switch_it_off(self, team, su, hops):
        team["joel"]["client"].put("/notifications/preferences",
                                   json={"event_type": "share.expiring", "in_app": False, "email": False})
        handle_event(self._fire(team, su, hops), [NOTIFY_QUEUE])
        assert team["joel"]["client"].get("/notifications").json()["total"] == 0
        assert team["meena"]["client"].get("/notifications").json()["total"] == 1

    def test_the_audit_listener_ignores_it(self, team, su, hops):
        from app.messaging.topology import AUDIT_QUEUE
        before = su.cursor()
        before.execute("SELECT count(*) FROM audit_logs")
        n = before.fetchone()[0]
        handle_event(self._fire(team, su, hops), [AUDIT_QUEUE])
        before.execute("SELECT count(*) FROM audit_logs")
        assert before.fetchone()[0] == n



# through the real broker, with the waits shrunk

@pytest.mark.pipeline
@pytest.mark.usefixtures("clean_queues")
class TestRealBuckets:
    def test_a_message_hops_through_real_buckets_and_fires_on_time(self, team, su, monkeypatch):
        from celery.contrib.testing.worker import start_worker

        from app.messaging.celery_app import celery_app

        monkeypatch.setattr(settings, "DELAY_SCALE", 0.0003)               # 1 day = 25.9 s, 6 h = 6.5 s, 1 h = 1.08 s
        share(team)
        env = delay_message(su)
        due_at = time.time() + 3.0
        env = {**env, "payload": {**env["payload"], "due_at": due_at}}
        delay.schedule(env, time.time())                                    # bucket 1 h (1.08 s), twice, then fire

        celery_app.conf.worker_prefetch_multiplier = 1
        with start_worker(celery_app, pool="solo", perform_ping_check=False, loglevel="CRITICAL", shutdown_timeout=20,
                          queues=["delay.relay"]):
            end = time.time() + 25
            found = []
            while time.time() < end and not found:
                found = rows(su, "share.expiring")
                time.sleep(0.2)
        assert len(found) == 1, "the notice never fired"
        fired_at = found[0][1].timestamp()
        assert due_at - 1.5 <= fired_at <= due_at + 3, f"fired {fired_at - due_at:+.2f} s from its due time"
        assert found[0][0]["event_id"] == f"{env['event_id']}-due"



# AC22: a link moved to Trash is erased by a delayed message after 30 days; a link restored before then is not

def trash_messages(su):
    return [env for env, _ in rows(su, "trash.delay")]


def link_exists(su, link_id) -> bool:
    cur = su.cursor()
    cur.execute("SELECT count(*) FROM links WHERE id = %s", (link_id,))
    return cur.fetchone()[0] == 1


def trash(team):
    r = team["meena"]["client"].delete(f"/links/{team['link']['id']}")
    assert r.status_code == 200, r.text
    return r.json()


class TestNeverEarly:
    def test_work_that_must_not_be_early_waits_one_more_small_bucket(self):
        assert delay.next_hop(1000 + 1800, 1000, never_early=True) == ("delay.share.1h", 3600)
        assert delay.next_hop(1000 + 1, 1000, never_early=True) == ("delay.share.1h", 3600)
        assert delay.next_hop(1000, 1000, never_early=True) is None
        assert delay.next_hop(900, 1000, never_early=True) is None

    def test_the_default_still_fires_early_for_the_share_notice(self):
        assert delay.next_hop(1000 + 1800, 1000) is None

    def test_a_trash_message_never_fires_before_it_is_due(self):
        due_at, now = 30 * DAY, 0.0
        while (hop := delay.next_hop(due_at, now, never_early=True)) is not None:
            now += hop[1]
        assert due_at <= now < due_at + 3600


class TestTrashScheduling:
    def test_moving_a_link_to_trash_schedules_one_erase_thirty_days_later(self, team, su):
        deleted = trash(team)
        (env,) = trash_messages(su)
        assert env["type"] == "trash.delay" and env["company_id"] == team["link"]["tenant_id"]
        stamp = datetime.fromisoformat(deleted["deleted_at"]).timestamp()
        assert env["payload"]["due_at"] == pytest.approx(stamp + 30 * DAY, abs=1)
        assert env["payload"]["event"]["link_id"] == team["link"]["id"]
        assert datetime.fromisoformat(env["payload"]["event"]["deleted_at"]).timestamp() == pytest.approx(stamp, abs=0.001)

    def test_bulk_trash_schedules_one_per_link(self, team, su):
        ids = [team["link"]["id"]]
        for n in range(2):
            ids.append(team["meena"]["client"].post("/links", json={
                "workspace_id": team["ws"], "destination_url": f"https://example.com/{n}"}).json()["id"])
        assert team["coord"]["client"].post("/links/bulk", json={"action": "trash", "link_ids": ids}).status_code == 200
        assert sorted(e["payload"]["event"]["link_id"] for e in trash_messages(su)) == sorted(ids)

    def test_a_refused_delete_schedules_nothing(self, team, su):
        assert team["joel"]["client"].delete(f"/links/{team['link']['id']}").status_code == 403
        assert trash_messages(su) == []

    def test_the_relay_starts_the_message_in_the_30_day_bucket(self, team, su, monkeypatch):
        sent = []
        monkeypatch.setattr(delay, "publish_to_queue", lambda task, q, env, **kw: sent.append((q, kw)))
        monkeypatch.setattr(outbox_module, "publish_event", lambda env, **kw: None)
        trash(team)
        outbox_module.relay_once()
        assert sent == [("delay.share.1d", {"expiration": None})]


class TestTrashErase:
    def test_a_link_still_in_trash_when_the_message_is_due_is_erased(self, team, su, hops):
        trash(team)
        env = due(trash_messages(su)[0])
        assert delay_worker.handle_relay(env) == "fired"
        assert not link_exists(su, team["link"]["id"])
        assert hops == []

    def test_a_message_that_is_not_due_only_hops(self, team, su, hops):
        trash(team)
        assert delay_worker.handle_relay(trash_messages(su)[0]) == "hopped"
        assert [q for q, _, _ in hops] == ["delay.share.1d"] and link_exists(su, team["link"]["id"])

    def test_a_message_less_than_an_hour_early_does_not_erase_yet(self, team, su, hops):
        trash(team)
        env = due(trash_messages(su)[0], seconds_from_now=+600)           # due in ten minutes
        assert delay_worker.handle_relay(env) == "hopped"
        assert [q for q, _, _ in hops] == ["delay.share.1h"] and link_exists(su, team["link"]["id"])

    def test_a_restored_link_is_not_erased(self, team, su, hops):
        trash(team)
        assert team["meena"]["client"].post(f"/links/{team['link']['id']}/restore").status_code == 200
        delay_worker.handle_relay(due(trash_messages(su)[0]))
        assert link_exists(su, team["link"]["id"])
        assert team["meena"]["client"].get(f"/links/{team['link']['id']}").json()["deleted_at"] is None

    def test_a_link_restored_and_trashed_again_is_only_erased_by_its_newer_message(self, team, su, hops):
        c = team["meena"]["client"]
        trash(team)
        c.post(f"/links/{team['link']['id']}/restore")
        trash(team)
        first, second = trash_messages(su)
        delay_worker.handle_relay(due(first))
        assert link_exists(su, team["link"]["id"]), "the old message erased a link that was trashed again"
        delay_worker.handle_relay(due(second))
        assert not link_exists(su, team["link"]["id"])

    def test_delivered_twice_it_erases_once_and_does_not_fail(self, team, su, hops):
        trash(team)
        env = due(trash_messages(su)[0])
        assert [delay_worker.handle_relay(env) for _ in range(3)] == ["fired", "skipped", "skipped"]

    def test_the_clicks_and_shares_of_an_erased_link_go_with_it(self, team, su, hops):
        share(team)
        cur = su.cursor()
        trash(team)
        delay_worker.handle_relay(due(trash_messages(su)[0]))
        cur.execute("SELECT count(*) FROM link_shares WHERE link_id = %s", (team["link"]["id"],))
        assert cur.fetchone()[0] == 0

    def test_the_cached_copy_of_an_erased_link_is_dropped(self, team, su, hops):
        from app.services import link_cache
        trash(team)
        code = team["link"]["short_code"]
        assert link_cache.get_cached(code) is not None                    # delete wrote the 410 copy through
        delay_worker.handle_relay(due(trash_messages(su)[0]))
        assert link_cache.get_cached(code) is None

    def test_after_the_erase_the_short_url_is_a_404_not_a_410(self, team, su, hops, client):
        trash(team)
        assert client.get(f"/{team['link']['short_code']}").status_code == 410
        delay_worker.handle_relay(due(trash_messages(su)[0]))
        assert client.get(f"/{team['link']['short_code']}").status_code == 404


@pytest.mark.pipeline
@pytest.mark.usefixtures("clean_queues")
class TestRealTrashErase:
    def _run(self, team, su, monkeypatch, restore: bool):
        from celery.contrib.testing.worker import start_worker

        from app.messaging.celery_app import celery_app
        from app.services import link_service

        monkeypatch.setattr(settings, "DELAY_SCALE", 0.0003)               # 1 h = 1.08 s
        monkeypatch.setattr(link_service, "TRASH_RETENTION_DAYS", 3.0 / 86400)   # "30 days" = 3 seconds
        trash(team)
        env = trash_messages(su)[0]
        due_at = env["payload"]["due_at"]
        delay.schedule(env, time.time())
        if restore:
            assert team["meena"]["client"].post(f"/links/{team['link']['id']}/restore").status_code == 200

        celery_app.conf.worker_prefetch_multiplier = 1
        early = False
        with start_worker(celery_app, pool="solo", perform_ping_check=False, loglevel="CRITICAL", shutdown_timeout=20,
                          queues=["delay.relay"]):
            end = time.time() + (8 if restore else 25)
            while time.time() < end:
                gone = not link_exists(su, team["link"]["id"])
                if gone:
                    early = time.time() < due_at - 0.25                    # polling slack
                    break
                time.sleep(0.2)
        return gone, early, due_at

    def test_a_trashed_link_is_erased_by_the_delayed_message_and_never_early(self, team, su, monkeypatch):
        gone, early, due_at = self._run(team, su, monkeypatch, restore=False)
        assert gone, "the delayed message never erased the link"
        assert not early, "the link was erased before its 30 days were up"

    def test_a_link_restored_before_then_survives_the_message(self, team, su, monkeypatch):
        gone, _, _ = self._run(team, su, monkeypatch, restore=True)
        assert not gone and link_exists(su, team["link"]["id"])
