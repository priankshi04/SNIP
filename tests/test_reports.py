"""
Phase G - click reports, AC17 and AC18.

The first groups call the report worker's ``handle_report`` directly with the queue message the API would have
published (no broker needed; the message is captured). The ``pipeline`` class at the end uses the real RabbitMQ and a
real worker. Files go to a throwaway bucket in your local MinIO; these tests skip themselves if MinIO is not running.
"""
import csv
import io
import time
from datetime import datetime, timedelta, timezone

import pytest

from conftest import new_workspace

from app.messaging import report_worker
from app.messaging.envelope import make_envelope
from app.messaging.event_workers import handle_event
from app.messaging.topology import NOTIFY_QUEUE
from app.services import minio_service, report_builder, report_service

TODAY = datetime.now(timezone.utc).date()
RANGE = {"start_date": str(TODAY - timedelta(days=6)), "end_date": str(TODAY), "format": "pdf"}



# set-up

@pytest.fixture(autouse=True)
def _minio():
    from app.core.config import settings

    try:
        client = minio_service.get_minio_client()
        bucket = settings.MINIO_REPORT_BUCKET
        if not client.bucket_exists(bucket):
            client.make_bucket(bucket)
        for obj in client.list_objects(bucket, recursive=True):
            client.remove_object(bucket, obj.object_name)
    except Exception as exc:                                        # pragma: no cover
        pytest.skip(f"MinIO is not reachable: {exc}")
    yield


@pytest.fixture()
def bus(monkeypatch, request):
    """Capture what the API and the worker publish, so no broker is needed (pipeline tests keep the real one)."""
    sent = {"requests": [], "retries": [], "dlq": []}
    if "pipeline" in request.keywords:
        return sent
    monkeypatch.setattr(report_service, "publish_to_queue",
                        lambda task, queue, env, **kw: sent["requests"].append(env))
    monkeypatch.setattr(report_worker, "publish_to_queue",
                        lambda task, queue, env, **kw: sent["retries"].append((queue, env, kw)))
    monkeypatch.setattr(report_worker, "publish_to_dlq",
                        lambda task, queue, env, reason: sent["dlq"].append((queue, env, reason)))
    return sent


def _add_clicks(su, link, n, days_ago=1, referrer="https://t.co/x", device="Mobile", bot=False, visitors=None):
    cur = su.cursor()
    when = datetime.now(timezone.utc) - timedelta(days=days_ago)
    for i in range(n):
        cur.execute(
            "INSERT INTO clicks (link_id, tenant_id, clicked_at, referrer, device, ip_hash, is_bot) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (link["id"], link["tenant_id"], when, referrer, device, f"visitor-{i % (visitors or n)}", bot))


@pytest.fixture()
def team(acme, su):
    coord = acme.add_user("arun", "COORDINATOR")
    meena = acme.add_user("meena", "MEMBER")
    ravi = acme.add_user("ravi", "MEMBER")
    joel = acme.add_user("joel", "VIEWER")
    ws = new_workspace(coord, "Diwali", [(meena, "MEMBER"), (joel, "VIEWER")])
    other_ws = new_workspace(coord, "Holi", [(ravi, "MEMBER")])
    a = meena["client"].post("/links", json={"workspace_id": ws, "destination_url": "https://example.com/a",
                                             "title": "Diwali sale"}).json()
    b = ravi["client"].post("/links", json={"workspace_id": other_ws, "destination_url": "https://example.com/b",
                                            "title": "Holi offer"}).json()
    _add_clicks(su, a, 6, visitors=3)
    _add_clicks(su, b, 4)
    _add_clicks(su, a, 5, bot=True)                                   # bots are never counted
    _add_clicks(su, a, 2, days_ago=60)                                # outside the 7-day range
    return {"acme": acme, "coord": coord, "meena": meena, "ravi": ravi, "joel": joel, "ws": ws, "other_ws": other_ws,
            "a": a, "b": b}


def _ask(client, **over):
    return client.post("/reports", json={**RANGE, **over})


def _work(bus, index=-1):
    """Run the worker on the message the API queued."""
    return report_worker.handle_report(bus["requests"][index])


def _report(client, rid):
    return client.get(f"/reports/{rid}").json()


def _tenant(team):
    return team["a"]["tenant_id"]


def _csv_rows(response):
    return list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))



# FR-RP1 / FR-RP2: request, build, download

class TestRequestAndBuild:
    def test_the_request_is_recorded_and_queued_and_answers_202(self, team, bus):
        r = _ask(team["coord"]["client"])
        assert r.status_code == 202, r.text
        body = r.json()
        assert body["status"] == "queued"
        assert [e["payload"]["report_id"] for e in bus["requests"]] == [body["id"]]
        row = _report(team["coord"]["client"], body["id"])
        assert row["status"] == "queued" and row["progress"] == 0 and row["download_url"] is None

    def test_the_worker_builds_a_pdf_and_stores_it(self, team, bus):
        rid = _ask(team["coord"]["client"]).json()["id"]
        assert _work(bus) == "ready"
        row = _report(team["coord"]["client"], rid)
        assert row["status"] == "ready" and row["progress"] == 100 and row["attempt"] == 1
        assert row["file_name"].endswith(".pdf") and row["file_size"] > 1000
        assert row["download_url"] == f"/reports/{rid}/download"
        d = team["coord"]["client"].get(f"/reports/{rid}/download")
        assert d.status_code == 200 and d.headers["content-type"] == "application/pdf"
        assert d.content[:5] == b"%PDF-" and "attachment" in d.headers["content-disposition"]

    def test_the_csv_lists_each_link_with_its_human_clicks_in_range(self, team, bus):
        rid = _ask(team["coord"]["client"], format="csv").json()["id"]
        _work(bus)
        d = team["coord"]["client"].get(f"/reports/{rid}/download")
        assert d.headers["content-type"].startswith("text/csv")
        by = {r["short_code"]: r for r in _csv_rows(d)}
        assert by[team["a"]["short_code"]]["clicks"] == "6"          # 5 bots and 2 old clicks are left out
        assert by[team["a"]["short_code"]]["unique_visitors"] == "3"
        assert by[team["b"]["short_code"]]["clicks"] == "4"

    def test_the_numbers_behind_the_pdf(self, team, bus):
        rid = _ask(team["coord"]["client"]).json()["id"]
        from app.database.connection import SessionLocal
        from app.models.report import Report

        s = SessionLocal()
        s.info.update(tenant_id=_tenant(team), user_id=team["coord"]["id"], user_role="COORDINATOR")
        data = report_builder.collect(s, s.query(Report).filter(Report.id == rid).one())
        s.close()
        assert data["total_clicks"] == 10 and data["unique_visitors"] == 4 and data["links_count"] == 2
        assert len(data["days"]) == 7 and sum(n for _, n in data["days"]) == 10
        assert data["referrers"][0] == ("https://t.co/x", 10) and data["devices"][0] == ("Mobile", 10)

    def test_progress_is_written_as_the_build_moves_on(self, team, bus, monkeypatch):
        _ask(team["coord"]["client"])
        seen = []
        real = report_worker._update

        def spy(report_id, tenant, **fields):
            if "progress" in fields:
                seen.append(fields["progress"])
            return real(report_id, tenant, **fields)

        monkeypatch.setattr(report_worker, "_update", spy)
        _work(bus)
        assert seen[0] == 0 and seen == sorted(seen)
        assert {10, 70, 85, 95} <= set(seen)

    def test_ready_publishes_report_ready_and_the_person_is_notified(self, team, bus, su, outbox):
        rid = _ask(team["coord"]["client"], email_me=True).json()["id"]
        _work(bus)
        cur = su.cursor()
        cur.execute("SELECT payload FROM outbox WHERE type = 'report.ready'")
        (env,) = [r[0] for r in cur.fetchall()]
        assert env["payload"]["report_id"] == rid and env["payload"]["email"] == "arun@acme.in"
        handle_event(env, [NOTIFY_QUEUE])
        n = team["coord"]["client"].get("/notifications").json()["items"][0]
        assert n["title"] == "Your report is ready" and n["link"] == "/reports"
        mail = outbox.last_to("arun@acme.in")
        assert mail["subject"] == "Your Snip report is ready"
        from app.services.email_service import PRIORITY_BULK, TEMPLATE_PRIORITY
        assert TEMPLATE_PRIORITY["report_ready"] == PRIORITY_BULK == 1       # FR-N3: never waits in front of an OTP

    def test_no_email_unless_chosen(self, team, bus, su, outbox):
        _ask(team["coord"]["client"], email_me=False)
        _work(bus)
        cur = su.cursor()
        cur.execute("SELECT payload FROM outbox WHERE type = 'report.ready'")
        handle_event(cur.fetchone()[0], [NOTIFY_QUEUE])
        assert not [m for m in outbox.to("arun@acme.in") if m["template"] == "report_ready"]
        assert team["coord"]["client"].get("/notifications").json()["total"] == 1

    def test_a_duplicate_delivery_of_a_finished_request_does_nothing(self, team, bus, su):
        _ask(team["coord"]["client"])
        assert _work(bus) == "ready"
        assert report_worker.handle_report(bus["requests"][0]) == "duplicate"
        cur = su.cursor()
        cur.execute("SELECT count(*) FROM outbox WHERE type = 'report.ready'")
        assert cur.fetchone()[0] == 1



# FR-RP5: a report only contains what the requester may see

class TestReadPolicy:
    def _codes(self, client, bus, **over):
        rid = _ask(client, format="csv", **over).json()["id"]
        _work(bus)
        return {r["short_code"] for r in _csv_rows(client.get(f"/reports/{rid}/download"))}

    def test_a_member_sees_only_their_workspace(self, team, bus):
        assert self._codes(team["meena"]["client"], bus) == {team["a"]["short_code"]}

    def test_a_coordinator_sees_every_workspace(self, team, bus):
        assert self._codes(team["coord"]["client"], bus) == {team["a"]["short_code"], team["b"]["short_code"]}

    def test_a_viewer_in_a_workspace_sees_its_links_only(self, team, bus):
        assert self._codes(team["joel"]["client"], bus) == {team["a"]["short_code"]}

    def test_a_viewer_with_only_a_single_share_sees_that_link_only(self, team, bus):
        solo = team["acme"].add_user("solo", "VIEWER")
        r = team["ravi"]["client"].post(f"/links/{team['b']['id']}/shares", json={"user_id": solo["id"]})
        assert r.status_code == 201
        assert self._codes(solo["client"], bus) == {team["b"]["short_code"]}

    def test_an_expired_share_drops_out_of_the_report(self, team, bus, su):
        solo = team["acme"].add_user("solo", "VIEWER")
        team["ravi"]["client"].post(f"/links/{team['b']['id']}/shares", json={"user_id": solo["id"]})
        su.cursor().execute("UPDATE link_shares SET expires_at = now() - interval '1 minute'")
        assert self._codes(solo["client"], bus) == set()

    def test_a_workspace_you_do_not_belong_to_is_refused(self, team, bus):
        r = _ask(team["meena"]["client"], workspace_id=team["other_ws"])
        assert r.status_code in (403, 404) and bus["requests"] == []         # a workspace you are not in is not even visible

    def test_a_workspace_report_covers_that_workspace_only(self, team, bus):
        assert self._codes(team["coord"]["client"], bus, workspace_id=team["other_ws"]) == {team["b"]["short_code"]}

    def test_admins_cannot_request_reports(self, team, bus):
        assert _ask(team["acme"].admin).status_code == 403

    def test_nobody_reads_or_downloads_someone_elses_report(self, team, bus):
        rid = _ask(team["coord"]["client"]).json()["id"]
        _work(bus)
        for who in ("meena", "joel"):
            assert team[who]["client"].get(f"/reports/{rid}").status_code == 404
            assert team[who]["client"].get(f"/reports/{rid}/download").status_code == 404
        assert team["meena"]["client"].get("/reports").json()["total"] == 0

    def test_another_company_cannot_see_it(self, team, bus, tenant_factory):
        rid = _ask(team["coord"]["client"]).json()["id"]
        other = tenant_factory("globex.in")
        stranger = other.add_user("sam", "COORDINATOR")
        assert stranger["client"].get(f"/reports/{rid}").status_code == 404



# FR-RP3 / AC17: a download is valid for 7 days, then 410

class TestDownloadExpiry:
    def test_not_ready_yet_is_409(self, team, bus):
        rid = _ask(team["coord"]["client"]).json()["id"]
        assert team["coord"]["client"].get(f"/reports/{rid}/download").status_code == 409

    def test_the_link_works_for_seven_days_then_returns_410(self, team, bus, monkeypatch):
        rid = _ask(team["coord"]["client"]).json()["id"]
        _work(bus)
        row = _report(team["coord"]["client"], rid)
        ready = datetime.fromisoformat(row["finished_at"])
        expires = datetime.fromisoformat(row["expires_at"])
        assert timedelta(days=6, hours=23) < expires - ready <= timedelta(days=7, minutes=1)

        c = team["coord"]["client"]
        monkeypatch.setattr(report_service, "utcnow", lambda: expires - timedelta(minutes=1))
        assert c.get(f"/reports/{rid}/download").status_code == 200
        monkeypatch.setattr(report_service, "utcnow", lambda: expires + timedelta(minutes=1))
        r = c.get(f"/reports/{rid}/download")
        assert r.status_code == 410 and "expired" in r.json()["detail"]
        again = _report(c, rid)
        assert again["expired"] is True and again["download_url"] is None

    def test_the_housekeeping_job_deletes_the_file_after_seven_days(self, team, bus, monkeypatch):
        rid = _ask(team["coord"]["client"]).json()["id"]
        _work(bus)
        key = f"{_tenant(team)}/{rid}.pdf"
        assert minio_service.download_report_file(key)
        assert report_service.purge_expired_files() == 0                   # still valid: nothing to delete
        monkeypatch.setattr(report_service, "utcnow", lambda: datetime.now(timezone.utc) + timedelta(days=8))
        assert report_service.purge_expired_files() == 1
        assert minio_service.download_report_file(key) is None
        assert team["coord"]["client"].get(f"/reports/{rid}/download").status_code == 410



# validation

class TestRequestValidation:
    @pytest.mark.parametrize("over", [
        {"format": "docx"},
        {"kind": "weekly"},
        {"start_date": str(TODAY), "end_date": str(TODAY - timedelta(days=1))},
        {"start_date": str(TODAY - timedelta(days=400)), "end_date": str(TODAY)},
        {"start_date": None, "end_date": None},
        {"kind": "links_export", "format": "pdf"},
    ])
    def test_bad_requests_are_refused_and_nothing_is_queued(self, team, bus, over):
        r = _ask(team["coord"]["client"], **over)
        assert r.status_code == 422 and bus["requests"] == []




#  AC18: retries, the DLQ, "Try again"

class TestFailures:
    @pytest.fixture()
    def broken(self, monkeypatch):
        def boom(*a, **k):
            raise RuntimeError("injected failure")
        monkeypatch.setattr(report_builder, "collect", boom)

    def test_each_failure_waits_in_a_retry_queue_with_the_right_delay(self, team, bus, broken):
        rid = _ask(team["coord"]["client"]).json()["id"]
        env = bus["requests"][0]
        assert report_worker.handle_report(env) == "retrying"
        row = _report(team["coord"]["client"], rid)
        assert row["status"] == "queued" and row["attempt"] == 1 and "injected failure" in row["error"]
        assert report_worker.handle_report(env) == "retrying"
        assert report_worker.handle_report(env) == "retrying"
        assert [q for q, _, _ in bus["retries"]] == [
            "reports.build.retry.30s", "reports.build.retry.2m", "reports.build.retry.10m"]
        assert bus["dlq"] == []

    def test_after_the_last_retry_it_is_failed_and_in_the_dlq(self, team, bus, broken, su):
        rid = _ask(team["coord"]["client"]).json()["id"]
        env = bus["requests"][0]
        results = [report_worker.handle_report(env) for _ in range(4)]
        assert results == ["retrying", "retrying", "retrying", "failed"]
        row = _report(team["coord"]["client"], rid)
        assert row["status"] == "failed" and row["attempt"] == 4 and "injected failure" in row["error"]
        ((queue, dead, reason),) = bus["dlq"]
        assert queue == "reports.build" and dead["payload"]["report_id"] == rid and "injected failure" in reason
        assert row["download_url"] is None
        cur = su.cursor()
        cur.execute("SELECT count(*) FROM outbox WHERE type = 'report.ready'")
        assert cur.fetchone()[0] == 0

    def test_try_again_creates_a_new_request_with_the_same_settings(self, team, bus, broken):
        c = team["coord"]["client"]
        rid = _ask(c, format="csv", workspace_id=team["ws"], email_me=True).json()["id"]
        for _ in range(4):
            report_worker.handle_report(bus["requests"][0])
        r = c.post(f"/reports/{rid}/retry")
        assert r.status_code == 202 and r.json()["id"] != rid
        new, old = _report(c, r.json()["id"]), _report(c, rid)
        assert (new["format"], new["workspace_id"], new["email_me"], new["range_start"]) == \
               (old["format"], old["workspace_id"], old["email_me"], old["range_start"])
        assert new["status"] == "queued" and old["status"] == "failed"
        assert len(bus["requests"]) == 2

    def test_only_a_failed_report_can_be_tried_again(self, team, bus):
        c = team["coord"]["client"]
        rid = _ask(c).json()["id"]
        assert c.post(f"/reports/{rid}/retry").status_code == 409

    def test_a_disabled_requester_fails_at_once_without_retries(self, team, bus, su):
        rid = _ask(team["meena"]["client"]).json()["id"]
        su.cursor().execute("UPDATE users SET status = 'DISABLED' WHERE email = 'meena@acme.in'")
        assert report_worker.handle_report(bus["requests"][0]) == "failed"
        assert bus["retries"] == [] and len(bus["dlq"]) == 1
        cur = su.cursor()
        cur.execute("SELECT status, error FROM reports WHERE id = %s", (rid,))
        status, error = cur.fetchone()
        assert status == "failed" and "no longer has access" in error

    def test_a_garbage_message_is_parked_not_lost(self, team, bus):
        assert report_worker.handle_report({"hello": "world"}) == "failed"
        assert len(bus["dlq"]) == 1

    def test_a_vanished_report_is_dropped(self, team, bus):
        env = make_envelope("report.requested", _tenant(team), {"report_id": "00000000-0000-0000-0000-000000000000"})
        assert report_worker.handle_report(env) == "duplicate"



# FR-RP7: list exports use the same pipeline

class TestLinkExports:
    def test_export_of_the_links_i_can_see_with_total_clicks(self, team, bus):
        c = team["coord"]["client"]
        rid = c.post("/reports", json={"kind": "links_export", "format": "csv", "workspace_id": team["ws"]}).json()["id"]
        _work(bus)
        d = c.get(f"/reports/{rid}/download")
        rows = _csv_rows(d)
        assert [r["short_code"] for r in rows] == [team["a"]["short_code"]]
        assert rows[0]["total_clicks"] == "8" and rows[0]["owner"] == "Meena Tester" and rows[0]["workspace"] == "Diwali"
        assert d.headers["content-disposition"].startswith('attachment; filename="snip-links-')

    def test_a_viewers_export_is_what_is_shared_with_them(self, team, bus):
        solo = team["acme"].add_user("solo", "VIEWER")
        team["ravi"]["client"].post(f"/links/{team['b']['id']}/shares", json={"user_id": solo["id"]})
        rid = solo["client"].post("/reports", json={"kind": "links_export", "format": "csv"}).json()["id"]
        _work(bus)
        rows = _csv_rows(solo["client"].get(f"/reports/{rid}/download"))
        assert [r["short_code"] for r in rows] == [team["b"]["short_code"]]

    def test_text_that_looks_like_a_formula_is_defused(self, team, bus):
        team["meena"]["client"].patch(f"/links/{team['a']['id']}", json={"title": '=HYPERLINK("http://evil")'})
        rid = team["meena"]["client"].post("/reports", json={"kind": "links_export", "format": "csv"}).json()["id"]
        _work(bus)
        text = team["meena"]["client"].get(f"/reports/{rid}/download").content.decode("utf-8-sig")
        assert "'=HYPERLINK" in text and ',=HYPERLINK' not in text



# FR-RP6: scheduled reports

class TestSchedules:
    MONDAY_0800 = datetime(2026, 12, 21, 8, 0, tzinfo=timezone.utc)          # 21 Dec 2026 is a Monday

    def _make(self, client, **over):
        body = {"format": "pdf", "range_days": 7, "weekday": 0, "hour": 8, "minute": 0, "email_me": True, **over}
        return client.post("/reports/schedules", json=body)

    def test_create_list_and_delete(self, team):
        c = team["coord"]["client"]
        r = self._make(c)
        assert r.status_code == 201
        assert [s["id"] for s in c.get("/reports/schedules").json()] == [r.json()["id"]]
        assert team["meena"]["client"].get("/reports/schedules").json() == []
        assert c.delete(f"/reports/schedules/{r.json()['id']}").status_code == 204
        assert c.get("/reports/schedules").json() == []

    @pytest.mark.parametrize("over", [{"weekday": 7}, {"hour": 24}, {"minute": 60}, {"range_days": 0},
                                      {"range_days": 500}, {"format": "docx"}])
    def test_bad_schedules_are_refused(self, team, over):
        assert self._make(team["coord"]["client"], **over).status_code == 422

    def test_a_due_schedule_queues_one_ordinary_request_and_only_once_a_day(self, team, bus, su):
        self._make(team["coord"]["client"])
        assert report_service.run_due_schedules(self.MONDAY_0800) == 1
        assert report_service.run_due_schedules(self.MONDAY_0800 + timedelta(minutes=30)) == 0
        (env,) = bus["requests"]
        assert env["type"] == "report.requested"                              # the same message a person's request makes
        cur = su.cursor()
        cur.execute("SELECT format, range_start, range_end, schedule_id IS NOT NULL, email_me FROM reports")
        fmt, start, end, scheduled, email_me = cur.fetchone()
        assert (fmt, end, scheduled, email_me) == ("pdf", datetime(2026, 12, 20).date(), True, True)
        assert (end - start).days == 6                                         # the 7 days before today
        assert _work(bus) == "ready"                                           # the worker cannot tell the difference
        assert team["coord"]["client"].get("/reports").json()["items"][0]["scheduled"] is True

    def test_not_due_before_the_time_or_on_another_day(self, team, bus):
        self._make(team["coord"]["client"])
        assert report_service.run_due_schedules(self.MONDAY_0800 - timedelta(minutes=1)) == 0
        assert report_service.run_due_schedules(self.MONDAY_0800 + timedelta(days=1)) == 0
        assert report_service.run_due_schedules(self.MONDAY_0800 + timedelta(days=7)) == 1   # next Monday

    def test_a_disabled_owner_gets_no_report(self, team, bus, su):
        self._make(team["meena"]["client"])
        su.cursor().execute("UPDATE users SET status = 'DISABLED' WHERE email = 'meena@acme.in'")
        assert report_service.run_due_schedules(self.MONDAY_0800) == 0 and bus["requests"] == []



# AC17 and AC18 through real RabbitMQ and a real worker

def _statuses_until(client, rid, want, timeout=60):
    seen, end = [], time.time() + timeout
    row = {}
    while time.time() < end:
        resp = client.get(f"/reports/{rid}")
        assert resp.status_code == 200, f"{resp.status_code} {resp.text}"
        row = resp.json()
        if not seen or seen[-1] != (row["status"], row["progress"]):
            seen.append((row["status"], row["progress"]))
        if row["status"] in want:
            return row, seen
        time.sleep(0.3)                                                   # the API rate limit applies to polling too
    return row, seen


@pytest.mark.pipeline
@pytest.mark.usefixtures("clean_queues")
class TestAC17AC18Pipeline:
    def test_ac17_202_fast_then_queued_running_ready_and_the_link_expires(self, team, monkeypatch):
        from celery.contrib.testing.worker import start_worker

        from app.messaging.celery_app import celery_app

        c = team["coord"]["client"]
        _ask(c)                                                             # warm the broker connection
        t0 = time.perf_counter()
        r = _ask(c, format="csv")
        took = time.perf_counter() - t0
        assert r.status_code == 202 and took < 0.2, f"POST /reports took {took * 1000:.0f} ms"
        rid = r.json()["id"]
        assert _report(c, rid)["status"] == "queued"                        # the screen shows "Queued"; nobody is working yet

        real_collect = report_builder.collect

        def slow(*a, **k):                                                   # make "running" visible to the poller
            time.sleep(0.8)
            return real_collect(*a, **k)

        monkeypatch.setattr(report_builder, "collect", slow)
        celery_app.conf.worker_prefetch_multiplier = 1
        with start_worker(celery_app, pool="solo", perform_ping_check=False, loglevel="CRITICAL", shutdown_timeout=20,
                          queues=["reports.build"]):
            row, seen = _statuses_until(c, rid, {"ready", "failed"})
        assert row["status"] == "ready", row
        states = [s for s, _ in seen]
        assert "running" in states and states[-1] == "ready", seen
        assert states.index("running") < states.index("ready")
        assert c.get(f"/reports/{rid}/download").status_code == 200

        expires = datetime.fromisoformat(row["expires_at"])
        monkeypatch.setattr(report_service, "utcnow", lambda: expires + timedelta(seconds=1))
        assert c.get(f"/reports/{rid}/download").status_code == 410

    def test_ac18_a_worker_that_keeps_failing_leaves_it_failed_and_in_the_dlq(self, team, monkeypatch):
        import httpx
        from celery.contrib.testing.worker import start_worker

        from app.core.config import settings
        from app.messaging.celery_app import celery_app

        def boom(*a, **k):
            raise RuntimeError("injected failure")

        monkeypatch.setattr(report_builder, "collect", boom)
        monkeypatch.setattr(settings, "REPORT_RETRY_DELAY_SCALE", 0.01)     # 30 s / 2 min / 10 min become 0.3 / 1.2 / 6 s
        c = team["coord"]["client"]
        rid = _ask(c).json()["id"]
        celery_app.conf.worker_prefetch_multiplier = 1
        with start_worker(celery_app, pool="solo", perform_ping_check=False, loglevel="CRITICAL", shutdown_timeout=20,
                          queues=["reports.build"]):
            row, _ = _statuses_until(c, rid, {"failed"}, timeout=60)
        assert row["status"] == "failed" and row["attempt"] == 4 and "injected failure" in row["error"]

        base, vhost = f"http://{settings.RABBITMQ_HOST}:{settings.RABBITMQ_MGMT_PORT}/api", settings.RABBITMQ_VHOST
        with httpx.Client(auth=(settings.RABBITMQ_USER, settings.RABBITMQ_PASSWORD), timeout=10) as http:
            def peek(queue):                      # reads the queue itself (the statistics page lags a few seconds)
                return http.post(f"{base}/queues/{vhost}/{queue}/get",
                                 json={"count": 10, "ackmode": "ack_requeue_true", "encoding": "auto"}).json()

            msgs = peek("reports.build.dlq")
            assert len(msgs) == 1
            assert "injected failure" in str(msgs[0]["properties"]["headers"])
            for q in ("reports.build", "reports.build.retry.30s", "reports.build.retry.2m", "reports.build.retry.10m"):
                assert peek(q) == []                                               # nothing left behind
