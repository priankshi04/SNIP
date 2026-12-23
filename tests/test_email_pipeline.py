"""
Phase E - email worker (FR-EM1..FR-EM6, FR-N3): AC20 (retry ladder, dead letter, Retry delivers once) and
AC21 (an OTP overtakes a queue of digests), plus the Admin Email log API and the idempotent send.

Real RabbitMQ (virtual host ``snip_test``) and the real email worker; only the SMTP call itself is replaced,
by a recorder that can be told to fail like Mailpit being stopped (connection refused) or like a 550.
"""
import json
import smtplib
import time

import pytest

from app.services import email_service as es

REAL_ENQUEUE = es.enqueue_email                     # captured before any fixture swaps it for the test mailbox
pytestmark = [pytest.mark.usefixtures("clean_queues")]


def _wait(predicate, seconds=40, step=0.1):
    end = time.time() + seconds
    while time.time() < end:
        if predicate():
            return True
        time.sleep(step)
    return predicate()


def _depth(queue):
    from app.messaging.celery_app import celery_app
    with celery_app.connection_for_read() as conn, conn.channel() as ch:
        return ch.queue_declare(queue, passive=True).message_count


def _first_in(queue):
    from app.messaging.celery_app import celery_app
    with celery_app.connection_for_read() as conn, conn.channel() as ch:
        msg = ch.basic_get(queue, no_ack=True)
        return msg


class FakeSMTP:
    """Stands in for Mailpit: records every delivery, or fails like a stopped / refusing server."""

    def __init__(self):
        self.sent: list[dict] = []
        self.attempts: list[float] = []
        self.mode = "ok"
        self.delay = 0.0

    def __call__(self, recipient, subject, body):
        self.attempts.append(time.time())
        if self.mode == "down":
            raise ConnectionRefusedError(10061, "No connection could be made because the target machine refused it")
        if self.mode == "421":
            raise smtplib.SMTPResponseException(421, b"service not available, try later")
        if self.mode == "550":
            raise smtplib.SMTPRecipientsRefused({recipient: (550, b"mailbox unavailable")})
        if self.delay:
            time.sleep(self.delay)
        self.sent.append({"to": recipient, "subject": subject, "body": body, "at": time.time()})


@pytest.fixture()
def smtp(monkeypatch):
    fake = FakeSMTP()
    monkeypatch.setattr("app.messaging.email_worker.smtp_deliver", fake)
    return fake


@pytest.fixture()
def real_mail(monkeypatch, acme):
    """Use the real enqueue_email (the default test mailbox swaps it out; ``acme`` pulls that fixture in first)."""
    import types
    mailbox_fake = es.enqueue_email
    monkeypatch.setattr(es, "enqueue_email", REAL_ENQUEUE)
    from app.core.config import settings
    monkeypatch.setattr(settings, "EMAIL_RETRY_DELAY_SCALE", 0.01)      # +10 s -> 0.1 s, +1 min -> 0.6 s, +10 min -> 6 s
    return types.SimpleNamespace(
        mailbox=lambda: monkeypatch.setattr(es, "enqueue_email", mailbox_fake),   # capture mail in the test mailbox
        real=lambda: monkeypatch.setattr(es, "enqueue_email", REAL_ENQUEUE),
    )


class Worker:
    def __enter__(self):
        from celery.contrib.testing.worker import start_worker
        from app.messaging.celery_app import celery_app
        celery_app.conf.worker_prefetch_multiplier = 1
        self._cm = start_worker(celery_app, pool="solo", queues=["email.send"], perform_ping_check=False,
                                loglevel="CRITICAL", shutdown_timeout=20)
        self._cm.__enter__()
        return self

    def __exit__(self, *exc):
        self._cm.__exit__(*exc)


@pytest.fixture()
def tenant_id(acme):
    return acme.admin.get("/auth/me").json()["tenant_id"]


def _log(su, **where):
    cur = su.cursor()
    cond = " AND ".join(f"{k} = %s" for k in where) or "TRUE"
    cur.execute(f"SELECT status, attempt, last_response, template, recipient, payload IS NOT NULL, event_id "
                f"FROM email_log WHERE {cond} ORDER BY id", tuple(where.values()))
    return cur.fetchall()


def _invite(tenant, to="viewer@acme.in"):
    return es.enqueue_email("invite", to, {
        "link": "https://snip.test/accept?token=abc", "first_name": "Meena S", "inviter_name": "Arun K",
        "company": "Acme", "role": "VIEWER", "expires_at": "2026-12-28T10:00:00+00:00", "note": None,
    }, company_id=tenant)



# happy path, idempotency, rendering

class TestSend:
    def test_the_worker_renders_the_template_sends_and_logs_it(self, real_mail, smtp, su, tenant_id):
        env = _invite(tenant_id)
        with Worker():
            assert _wait(lambda: len(smtp.sent) == 1)
            assert _wait(lambda: _log(su, event_id=env["event_id"])[:1] and _log(su, event_id=env["event_id"])[0][0] == "sent")
        sent = smtp.sent[0]
        assert sent["to"] == "viewer@acme.in" and "invited you to Acme on Snip" in sent["subject"]
        assert "https://snip.test/accept?token=abc" in sent["body"]
        status, attempt, response, template, recipient, has_payload, _ = _log(su, event_id=env["event_id"])[0]
        assert (status, attempt, template, recipient) == ("sent", 1, "invite", "viewer@acme.in")
        assert response == "250 OK" and has_payload is False       # sent: the stored message is dropped
        assert _wait(lambda: _depth("email.send") == 0, 10)

    def test_the_same_event_delivered_twice_sends_one_email(self, real_mail, smtp, su, tenant_id):
        from app.messaging.publisher import EMAIL_TASK, publish_to_queue
        env = _invite(tenant_id)
        publish_to_queue(EMAIL_TASK, "email.send", env, priority=5)           # the broker delivers it twice
        with Worker():
            assert _wait(lambda: _depth("email.send") == 0 and len(smtp.attempts) >= 1)
            time.sleep(1.0)
        assert len(smtp.sent) == 1
        assert [r[1] for r in _log(su, event_id=env["event_id"])] == [1]       # attempt counted once

    def test_security_mail_is_never_kept_in_the_log(self, real_mail, smtp, su, tenant_id):
        env = es.enqueue_email("otp", "arun@acme.in", {"otp": "482913", "purpose": "EMAIL_LOGIN"}, company_id=tenant_id)
        with Worker():
            assert _wait(lambda: len(smtp.sent) == 1)
            assert _wait(lambda: _log(su, event_id=env["event_id"]) != [])
        row = _log(su, event_id=env["event_id"])[0]
        assert row[3] == "otp" and row[5] is False
        cur = su.cursor()
        cur.execute("SELECT count(*) FROM email_log WHERE payload::text LIKE '%482913%' OR last_response LIKE '%482913%'")
        assert cur.fetchone()[0] == 0                                          # the code is not written to the log

    def test_priorities_by_kind_of_mail(self, real_mail):
        assert es.TEMPLATE_PRIORITY["otp"] == 9 and es.TEMPLATE_PRIORITY["verification_link"] == 9
        assert es.TEMPLATE_PRIORITY["invite"] == 5 and es.PRIORITY_BULK == 1
        first = _first_in  # noqa: F841 - message properties are checked below
        es.send_magic_link_email("a@acme.in", "https://x/reset?token=1", purpose="PASSWORD_RESET_LINK")
        assert _first_in("email.send").properties["priority"] == 9



# AC20: Mailpit stopped -> +10 s, +1 min, +10 min -> Failed in email.dlq -> Retry delivers it once

class TestAC20:
    def test_retry_ladder_then_dead_letter_then_retry_delivers_exactly_once(self, real_mail, smtp, su, tenant_id, acme):
        smtp.mode = "down"                                                     # docker compose stop mailpit
        env = _invite(tenant_id)
        with Worker():
            assert _wait(lambda: _depth("email.dlq") == 1, 40), (smtp.attempts, _log(su))
        assert len(smtp.attempts) == 4                                         # 1 try + 3 retries

        gaps = [round(b - a, 2) for a, b in zip(smtp.attempts, smtp.attempts[1:])]
        for got, want in zip(gaps, (0.1, 0.6, 6.0)):                           # +10 s, +1 min, +10 min at scale 0.01
            assert want * 0.8 <= got <= want * 3 + 1.0, gaps
        assert gaps[0] < gaps[1] < gaps[2]

        status, attempt, response, template, _, has_payload, _ = _log(su, event_id=env["event_id"])[0]
        assert (status, attempt) == ("failed", 4) and "refused" in response.lower() and has_payload is True
        dead = _first_in("email.dlq")
        assert "refused" in dead.headers["x-failure-reason"].lower()
        assert json.loads(dead.body)[0][0]["event_id"] == env["event_id"]
        from app.messaging.publisher import EMAIL_TASK, publish_to_dlq
        publish_to_dlq(EMAIL_TASK, "email.send", env, "put back so Retry can clean it")   # (we consumed it above)

        # Mailpit is back; the Admin clicks "Retry now"
        smtp.mode = "ok"
        log_id = acme.admin.get("/admin/email-log").json()["items"][0]["id"]
        with Worker():
            r = acme.admin.post(f"/admin/email-log/{log_id}/retry")
            assert r.status_code == 200, r.text
            assert _wait(lambda: len(smtp.sent) == 1)
            assert _wait(lambda: _log(su, event_id=env["event_id"])[0][0] == "sent")
            time.sleep(1.0)
        assert len(smtp.sent) == 1                                             # delivered exactly once
        assert _depth("email.dlq") == 0                                        # and the dead letter is gone
        again = acme.admin.post(f"/admin/email-log/{log_id}/retry")
        assert again.status_code == 409                                        # a sent email cannot be re-sent

    def test_a_4xx_is_temporary_and_a_5xx_goes_straight_to_the_dlq(self, real_mail, smtp, su, tenant_id):
        smtp.mode = "550"
        env = _invite(tenant_id, "nobody@acme.in")
        with Worker():
            assert _wait(lambda: _depth("email.dlq") == 1, 15)
            time.sleep(0.8)
        assert len(smtp.attempts) == 1                                         # no retries for a permanent failure
        status, attempt, response, *_ = _log(su, event_id=env["event_id"])[0]
        assert (status, attempt) == ("failed", 1) and response.startswith("550")

        smtp.mode = "421"
        smtp.attempts.clear()
        env2 = _invite(tenant_id, "later@acme.in")
        with Worker():
            assert _wait(lambda: len(smtp.attempts) >= 2, 15)
        row = _log(su, event_id=env2["event_id"])[0]
        assert row[0] in ("retrying", "failed") and row[2].startswith("421")

    def test_an_otp_that_fails_every_attempt_is_failed_and_cannot_be_retried_from_the_log(self, real_mail, smtp, su,
                                                                                          tenant_id, acme):
        smtp.mode = "down"
        env = es.enqueue_email("otp", "arun@acme.in", {"otp": "111222", "purpose": "EMAIL_LOGIN"}, company_id=tenant_id)
        with Worker():
            assert _wait(lambda: _depth("email.dlq") == 1, 40)
        log = acme.admin.get("/admin/email-log", params={"status": "failed"}).json()
        item = [i for i in log["items"] if i["event_id"] == env["event_id"]][0]
        assert item["retryable"] is False and item["priority"] == 9           # priority 9 survived every retry
        r = acme.admin.post(f"/admin/email-log/{item['id']}/retry")
        assert r.status_code == 409 and "new one" in r.json()["detail"]

    def test_priority_9_is_kept_when_a_message_goes_round_the_retry_queues(self, real_mail, smtp, su, tenant_id):
        smtp.mode = "down"
        es.enqueue_email("otp", "arun@acme.in", {"otp": "333444", "purpose": "EMAIL_LOGIN"}, company_id=tenant_id)
        with Worker():
            assert _wait(lambda: len(smtp.attempts) >= 3, 20)
        # the message that is waiting (or already dead) still carries priority 9
        for queue in ("email.send.retry.10m", "email.send.retry.1m", "email.dlq", "email.send"):
            msg = _first_in(queue)
            if msg is not None:
                assert msg.properties["priority"] == 9
                return
        pytest.fail("the message was not found in any queue")



# AC21: 500 digests queued, then an OTP -> the OTP is delivered first

class TestAC21:
    def test_an_otp_requested_after_500_digests_is_delivered_before_them(self, real_mail, smtp, tenant_id):
        for i in range(500):
            es.enqueue_email("invite", f"digest{i}@acme.in", {
                "link": "https://x", "first_name": "A", "inviter_name": "B", "company": "C", "role": "MEMBER",
                "expires_at": "2026-12-28T10:00:00+00:00", "note": None}, priority=es.PRIORITY_BULK, company_id=tenant_id)
        es.enqueue_email("otp", "arun@acme.in", {"otp": "555666", "purpose": "EMAIL_LOGIN"}, company_id=tenant_id)
        assert _depth("email.send") == 501
        with Worker():
            assert _wait(lambda: len(smtp.sent) >= 5, 30)
        assert smtp.sent[0]["to"] == "arun@acme.in" and "555666" in smtp.sent[0]["body"]

    def test_an_otp_overtakes_digests_that_are_already_being_sent(self, real_mail, smtp, tenant_id):
        smtp.delay = 0.01
        for i in range(300):
            es.enqueue_email("invite", f"digest{i}@acme.in", {
                "link": "https://x", "first_name": "A", "inviter_name": "B", "company": "C", "role": "MEMBER",
                "expires_at": "2026-12-28T10:00:00+00:00", "note": None}, priority=es.PRIORITY_BULK, company_id=tenant_id)
        with Worker():
            assert _wait(lambda: len(smtp.sent) >= 20, 30)
            es.enqueue_email("otp", "arun@acme.in", {"otp": "777888", "purpose": "EMAIL_LOGIN"}, company_id=tenant_id)
            assert _wait(lambda: any(m["to"] == "arun@acme.in" for m in smtp.sent), 30)
            position = [m["to"] for m in smtp.sent].index("arun@acme.in")
            assert _wait(lambda: len(smtp.sent) >= 301, 60)
        assert position < 60, position                                         # about 20 were already out; the rest waited



# a dead broker never loses an email (outbox fallback)

class TestBrokerDown:
    def test_if_rabbitmq_is_down_the_email_waits_in_the_outbox_and_goes_out_later(self, real_mail, smtp, su, tenant_id,
                                                                                   monkeypatch):
        import app.messaging.publisher as pub
        real = pub.publish_to_queue
        monkeypatch.setattr(pub, "publish_to_queue", lambda *a, **k: (_ for _ in ()).throw(ConnectionError("down")))
        env = _invite(tenant_id)
        cur = su.cursor()
        cur.execute("SELECT type, published_at FROM outbox WHERE event_id = %s", (env["event_id"],))
        assert cur.fetchone() == ("email.send", None)

        monkeypatch.setattr(pub, "publish_to_queue", real)                     # broker is back
        import app.messaging.outbox as outbox
        monkeypatch.setattr(outbox, "publish_to_queue", real)
        assert outbox.relay_once() == 1
        with Worker():
            assert _wait(lambda: len(smtp.sent) == 1)



# Admin "Email log" API

class TestEmailLogApi:
    def _fail_two(self, smtp, tenant_id, su):
        smtp.mode = "550"
        a = _invite(tenant_id, "a@acme.in")
        b = _invite(tenant_id, "b@acme.in")
        with Worker():
            assert _wait(lambda: _depth("email.dlq") == 2, 20)
        return a, b

    def test_lists_template_recipient_attempt_response_and_status(self, real_mail, smtp, su, tenant_id, acme):
        self._fail_two(smtp, tenant_id, su)
        j = acme.admin.get("/admin/email-log").json()
        assert j["total"] == 2 and j["failed"] == 2
        item = j["items"][0]
        assert {"id", "event_id", "to", "template", "priority", "attempt", "max_attempts", "last_response",
                "next_try_at", "status", "retryable"} <= set(item)
        assert item["max_attempts"] == 4 and item["status"] == "failed" and item["last_response"].startswith("550")
        assert acme.admin.get("/admin/email-log", params={"status": "sent"}).json()["total"] == 0
        assert acme.admin.get("/admin/email-log", params={"status": "bogus"}).status_code == 422

    def test_retry_all_failed(self, real_mail, smtp, su, tenant_id, acme):
        self._fail_two(smtp, tenant_id, su)
        smtp.mode = "ok"
        with Worker():
            r = acme.admin.post("/admin/email-log/retry-failed")
            assert r.status_code == 200 and r.json() == {"retried": 2, "skipped": 0}
            assert _wait(lambda: len(smtp.sent) == 2)
            time.sleep(0.8)
        assert sorted(m["to"] for m in smtp.sent) == ["a@acme.in", "b@acme.in"]   # each exactly once
        assert acme.admin.get("/admin/email-log").json()["failed"] == 0
        assert acme.admin.post("/admin/email-log/retry-failed").json() == {"retried": 0, "skipped": 0}

    def test_only_an_admin_of_that_company_can_see_or_retry(self, real_mail, smtp, su, tenant_id, acme, tenant_factory):
        self._fail_two(smtp, tenant_id, su)
        real_mail.mailbox()                                                    # creating users needs the test mailbox
        coordinator = acme.add_user("arun", "COORDINATOR")
        assert coordinator["client"].get("/admin/email-log").status_code == 403
        assert coordinator["client"].post("/admin/email-log/retry-failed").status_code == 403

        globex = tenant_factory("globex.com")
        real_mail.real()
        assert globex.admin.get("/admin/email-log").json()["total"] == 0       # another company sees nothing of ours
        log_id = acme.admin.get("/admin/email-log").json()["items"][0]["id"]
        assert globex.admin.post(f"/admin/email-log/{log_id}/retry").status_code == 404

    def test_row_level_security_hides_the_log_from_a_plain_connection(self, real_mail, smtp, su, tenant_id, app_conn):
        self._fail_two(smtp, tenant_id, su)
        cur = app_conn.cursor()
        cur.execute("SELECT count(*) FROM email_log")
        assert cur.fetchone()[0] == 0
