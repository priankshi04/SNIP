"""
 events, notifications, audit and the session revoker.

Most tests need no broker: the API writes each event to the ``outbox`` table in the same transaction as the change,
and the listeners are called directly with that stored envelope (``handle_event``). The class marked ``pipeline`` at
the end sends the same events through real RabbitMQ and real workers.
"""
import json

import pytest

from conftest import new_workspace

from app.messaging.event_workers import handle_event
from app.messaging.topology import AUDIT_QUEUE, NOTIFY_QUEUE, SESSIONS_QUEUE
from app.services import email_service as es

REAL_ENQUEUE = es.enqueue_email                 # captured before the test mailbox replaces it


def _events(su, kind=None):
    cur = su.cursor()
    cur.execute("SELECT payload FROM outbox WHERE (%s IS NULL OR type = %s) ORDER BY id", (kind, kind))
    return [r[0] for r in cur.fetchall()]


def _count(su, table, where="TRUE", args=()):
    cur = su.cursor()
    cur.execute(f"SELECT count(*) FROM {table} WHERE {where}", args)
    return cur.fetchone()[0]


@pytest.fixture()
def team(acme):
    coord = acme.add_user("arun", "COORDINATOR")
    meena = acme.add_user("meena", "MEMBER")
    joel = acme.add_user("joel", "VIEWER")
    ws = new_workspace(coord, "Diwali", [(meena, "MEMBER")])
    link = meena["client"].post("/links", json={"workspace_id": ws, "destination_url": "https://example.com/a",
                                                  "title": "Diwali sale"}).json()
    return {"acme": acme, "coord": coord, "meena": meena, "joel": joel, "ws": ws, "link": link}


def _share(team, who="joel"):
    r = team["meena"]["client"].post(f"/links/{team['link']['id']}/shares", json={"user_id": team[who]["id"]})
    assert r.status_code == 201, r.text
    return r



# the events the API publishes

class TestEventsAreStoredWithTheChange:
    def test_sharing_a_link_stores_one_self_contained_event(self, team, su):
        _share(team)
        (env,) = _events(su, "link.shared")
        assert len(env["event_id"]) == 26 and env["company_id"] == team["link"]["tenant_id"]
        p = env["payload"]
        assert p["shared_with_user_id"] == team["joel"]["id"] and p["shared_with_email"] == "joel@acme.in"
        assert p["shared_by_name"] == "Meena Tester" and p["short_code"] == team["link"]["short_code"]
        assert p["title"] == "Diwali sale" and p["open_url"].endswith("/shared") and p["ends_at"]

    def test_a_failed_share_stores_no_event(self, team, su):
        _share(team)
        before = len(_events(su, "link.shared"))
        again = team["meena"]["client"].post(f"/links/{team['link']['id']}/shares", json={"user_id": team["joel"]["id"]})
        assert again.status_code == 409
        assert len(_events(su, "link.shared")) == before                     # rolled back with the change

    def test_edit_and_delete_events_name_the_actor_and_the_owner(self, team, su):
        r = team["coord"]["client"].patch(f"/links/{team['link']['id']}",
                                          json={"title": "New title", "destination_url": "https://example.com/z"})
        assert r.status_code == 200, r.text
        (upd,) = _events(su, "link.updated")
        assert upd["payload"]["actor_id"] == team["coord"]["id"] and upd["payload"]["owner_id"] == team["meena"]["id"]
        assert sorted(upd["payload"]["changes"]) == ["destination", "title"]
        assert team["coord"]["client"].delete(f"/links/{team['link']['id']}").status_code == 200
        (dele,) = _events(su, "link.deleted")
        assert dele["payload"]["short_code"] == team["link"]["short_code"]

    def test_an_edit_that_changes_nothing_stores_no_event(self, team, su):
        team["meena"]["client"].patch(f"/links/{team['link']['id']}", json={"title": "Diwali sale"})
        assert _events(su, "link.updated") == []

    def test_disabling_a_user_stores_an_event_naming_the_coordinators_to_tell(self, team, su):
        r = team["acme"].admin.patch(f"/admin/users/{team['meena']['id']}/disable", json={"reason": "left"})
        assert r.status_code == 200
        (env,) = _events(su, "user.disabled")
        assert env["payload"]["user_id"] == team["meena"]["id"]
        assert env["payload"]["notify_user_ids"] == [team["coord"]["id"]]

    def test_password_reset_events_never_contain_a_code_or_a_link(self, acme, su, outbox):
        member = acme.add_user("meena", "MEMBER")
        assert acme.admin.post(f"/admin/users/{member['id']}/reset-link").status_code == 200
        client = acme.make_client()
        client.post("/auth/password-reset/request-otp", json={"email": member["email"]})
        evs = _events(su, "password.reset_requested")
        assert evs and all(set(e["payload"]) == {"user_id", "via"} for e in evs)
        assert "token" not in json.dumps(evs) and "http" not in json.dumps(evs)



# AC19: one in-app notification, one email, one audit row - even if delivered twice

class TestAC19:
    def test_sharing_creates_one_notification_one_email_one_audit_row_even_delivered_twice(self, team, su, outbox):
        _share(team)
        (env,) = _events(su, "link.shared")
        queues = [NOTIFY_QUEUE, AUDIT_QUEUE, SESSIONS_QUEUE]
        before_mail = len(outbox.to("joel@acme.in"))
        handle_event(env, queues)
        handle_event(env, queues)                                            # the broker delivers it twice

        assert _count(su, "notifications", "user_id = %s", (team["joel"]["id"],)) == 1
        assert len(outbox.to("joel@acme.in")) - before_mail == 1
        assert _count(su, "audit_logs", "action = 'LINK_SHARED'") == 1
        mail = outbox.last_to("joel@acme.in")
        assert mail["subject"] == "Meena Tester shared a link with you on Snip" and "Diwali sale" in mail["body"]

    def test_the_viewer_sees_it_in_their_feed_with_an_unread_count(self, team, su):
        _share(team)
        handle_event(_events(su, "link.shared")[0], [NOTIFY_QUEUE])
        c = team["joel"]["client"]
        assert c.get("/notifications/unread-count").json() == {"unread": 1}
        j = c.get("/notifications").json()
        assert j["unread"] == 1 and j["total"] == 1
        item = j["items"][0]
        assert item["title"] == "Meena Tester shared a link with you" and item["read"] is False and item["link"] == "/shared"

    def test_the_audit_row_is_visible_to_the_admin_with_actor_and_target(self, team, su):
        _share(team)
        handle_event(_events(su, "link.shared")[0], [AUDIT_QUEUE])
        logs = team["acme"].admin.get("/admin/audit-logs", params={"action": "LINK_SHARED"}).json()
        assert logs["total"] == 1
        row = logs["logs"][0]
        assert row["actor_user_id"] == team["meena"]["id"] and row["target_user_id"] == team["joel"]["id"]



# who gets told what

class TestWhoIsNotified:
    def test_the_owner_is_told_when_someone_else_edits_or_deletes_their_link(self, team, su):
        team["coord"]["client"].patch(f"/links/{team['link']['id']}", json={"title": "Changed by Arun"})
        team["coord"]["client"].delete(f"/links/{team['link']['id']}")
        for env in _events(su):
            handle_event(env, [NOTIFY_QUEUE, AUDIT_QUEUE])
        items = team["meena"]["client"].get("/notifications").json()["items"]
        assert [i["title"] for i in items] == [
            f"Arun Tester moved to Trash your link snip.to/{team['link']['short_code']}",
            f"Arun Tester changed your link snip.to/{team['link']['short_code']}",
        ]
        assert team["coord"]["client"].get("/notifications").json()["total"] == 0     # the actor is not told
        assert _count(su, "audit_logs", "action IN ('LINK_UPDATED', 'LINK_DELETED')") == 2

    def test_you_are_not_told_about_your_own_changes(self, team, su):
        team["meena"]["client"].patch(f"/links/{team['link']['id']}", json={"title": "Mine"})
        for env in _events(su, "link.updated"):
            handle_event(env, [NOTIFY_QUEUE])
        assert team["meena"]["client"].get("/notifications").json()["total"] == 0

    def test_coordinators_are_told_when_a_person_is_disabled(self, team, su):
        team["acme"].admin.patch(f"/admin/users/{team['joel']['id']}/disable")
        handle_event(_events(su, "user.disabled")[0], [NOTIFY_QUEUE])
        j = team["coord"]["client"].get("/notifications").json()
        assert j["total"] == 1 and "was disabled" in j["items"][0]["title"]
        assert team["meena"]["client"].get("/notifications").json()["total"] == 0

    def test_the_session_revoker_signs_a_disabled_user_out_everywhere(self, team, su):
        cur = su.cursor()
        cur.execute("SELECT count(*) FROM user_sessions WHERE user_id = %s AND revoked_at IS NULL", (team["joel"]["id"],))
        assert cur.fetchone()[0] >= 1
        team["acme"].admin.patch(f"/admin/users/{team['joel']['id']}/disable")
        cur.execute("UPDATE user_sessions SET revoked_at = NULL WHERE user_id = %s", (team["joel"]["id"],))
        handle_event(_events(su, "user.disabled")[0], [SESSIONS_QUEUE])
        cur.execute("SELECT count(*) FROM user_sessions WHERE user_id = %s AND revoked_at IS NULL", (team["joel"]["id"],))
        assert cur.fetchone()[0] == 0

    def test_the_audit_listener_skips_events_that_already_have_an_audit_row(self, team, su):
        team["acme"].admin.patch(f"/admin/users/{team['joel']['id']}/disable")
        before = _count(su, "audit_logs")
        handle_event(_events(su, "user.disabled")[0], [AUDIT_QUEUE])
        assert _count(su, "audit_logs") == before                            # USER_DISABLED was written by the request



# preferences

class TestPreferences:
    def test_defaults_and_the_always_on_rows(self, team):
        j = team["joel"]["client"].get("/notifications/preferences").json()
        by = {i["event_type"]: i for i in j["items"]}
        assert by["link.shared"]["in_app"] is True and by["link.shared"]["email"] is True
        assert by["link.updated"]["in_app"] is True and by["link.updated"]["email"] is False
        assert [a["key"] for a in j["always_on"]] == ["auth.codes", "auth.password_reset"]

    def test_turning_email_off_keeps_the_in_app_notification_and_sends_no_mail(self, team, su, outbox):
        c = team["joel"]["client"]
        assert c.put("/notifications/preferences",
                     json={"event_type": "link.shared", "in_app": True, "email": False}).status_code == 200
        _share(team)
        before = len(outbox.to("joel@acme.in"))
        handle_event(_events(su, "link.shared")[0], [NOTIFY_QUEUE])
        assert len(outbox.to("joel@acme.in")) == before
        assert c.get("/notifications").json()["total"] == 1

    def test_turning_in_app_off_stores_nothing_but_still_emails(self, team, su, outbox):
        c = team["joel"]["client"]
        c.put("/notifications/preferences", json={"event_type": "link.shared", "in_app": False, "email": True})
        _share(team)
        before = len(outbox.to("joel@acme.in"))
        handle_event(_events(su, "link.shared")[0], [NOTIFY_QUEUE])
        assert c.get("/notifications").json()["total"] == 0
        assert len(outbox.to("joel@acme.in")) == before + 1

    def test_sign_in_codes_and_password_resets_cannot_be_switched_off(self, team):
        c = team["joel"]["client"]
        for key in ("auth.codes", "auth.password_reset", "otp", "nonsense"):
            r = c.put("/notifications/preferences", json={"event_type": key, "in_app": False, "email": False})
            assert r.status_code == 422, key

    def test_one_persons_choice_does_not_change_anothers(self, team, su):
        team["joel"]["client"].put("/notifications/preferences",
                                   json={"event_type": "link.shared", "in_app": False, "email": False})
        j = team["meena"]["client"].get("/notifications/preferences").json()
        assert {i["event_type"]: i for i in j["items"]}["link.shared"]["in_app"] is True



# the Notifications page API

class TestNotificationsApi:
    @pytest.fixture()
    def three(self, team, su):
        for i in range(3):
            second = team["meena"]["client"].post("/links", json={"workspace_id": team["ws"],
                                                                  "destination_url": f"https://example.com/{i}"}).json()
            joel = team["acme"].add_user(f"v{i}", "VIEWER") if False else None  # noqa: F841
            team["coord"]["client"].patch(f"/links/{second['id']}", json={"title": f"T{i}"})
        for env in _events(su, "link.updated"):
            handle_event(env, [NOTIFY_QUEUE])
        return team

    def test_mark_one_and_mark_all_as_read(self, three):
        c = three["meena"]["client"]
        j = c.get("/notifications").json()
        assert j["total"] == 3 and j["unread"] == 3
        first = j["items"][0]["id"]
        assert c.post(f"/notifications/{first}/read").json()["read"] is True
        assert c.get("/notifications/unread-count").json() == {"unread": 2}
        assert c.get("/notifications", params={"unread_only": True}).json()["total"] == 2
        assert c.post("/notifications/mark-all-read").json() == {"updated": 2}
        assert c.get("/notifications/unread-count").json() == {"unread": 0}
        assert c.get("/notifications").json()["total"] == 3                  # still listed, just read

    def test_paging(self, three):
        j = three["meena"]["client"].get("/notifications", params={"limit": 2, "offset": 2}).json()
        assert j["total"] == 3 and len(j["items"]) == 1

    def test_nobody_can_read_or_mark_someone_elses_notification(self, three, app_conn):
        mine = three["meena"]["client"].get("/notifications").json()["items"][0]["id"]
        assert three["joel"]["client"].post(f"/notifications/{mine}/read").status_code == 404
        assert three["joel"]["client"].get("/notifications").json()["total"] == 0
        cur = app_conn.cursor()
        cur.execute("SELECT count(*) FROM notifications")
        assert cur.fetchone()[0] == 0                                        # a plain connection sees no rows at all

    def test_login_is_required(self, team, make_client):
        assert make_client().get("/notifications").status_code in (401, 403)



# AC19 through real RabbitMQ and real workers

@pytest.mark.pipeline
@pytest.mark.usefixtures("clean_queues")
class TestAC19Pipeline:
    def test_a_share_published_twice_gives_one_notification_one_email_one_audit_row(self, team, su, monkeypatch):
        import time

        from celery.contrib.testing.worker import start_worker

        from app.messaging.celery_app import celery_app
        from app.messaging.publisher import publish_event

        monkeypatch.setattr(es, "enqueue_email", REAL_ENQUEUE)               # real queue, not the test mailbox
        sent = []
        monkeypatch.setattr("app.messaging.email_worker.smtp_deliver",
                            lambda to, subject, body: sent.append((to, subject, body)))

        _share(team)                                    # the commit publishes link.shared to snip.events
        (env,) = _events(su, "link.shared")
        publish_event(env)                              # ...and the broker "delivers it again"

        celery_app.conf.worker_prefetch_multiplier = 1
        with start_worker(celery_app, pool="solo", perform_ping_check=False, loglevel="CRITICAL", shutdown_timeout=20,
                          queues=[NOTIFY_QUEUE, AUDIT_QUEUE, SESSIONS_QUEUE, "email.send"]):
            end = time.time() + 30
            while time.time() < end and not (sent and _count(su, "notifications") and _count(su, "audit_logs", "action = 'LINK_SHARED'")):
                time.sleep(0.2)
            time.sleep(1.5)                             # room for the duplicate to (not) do anything

        assert _count(su, "notifications", "user_id = %s", (team["joel"]["id"],)) == 1
        assert [m[0] for m in sent] == ["joel@acme.in"]
        assert _count(su, "audit_logs", "action = 'LINK_SHARED'") == 1
        cur = su.cursor()
        cur.execute("SELECT status, attempt FROM email_log WHERE recipient = 'joel@acme.in'")
        assert cur.fetchall() == [("sent", 1)]
