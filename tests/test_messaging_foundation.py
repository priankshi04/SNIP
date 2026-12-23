"""  messaging core: topology , envelope , priority
, dead-letter queues, idempotent consumers , outbox  and an
end-to-end Celery worker that receives the same event twice and acts once.
These tests use a real RabbitMQ (virtual host ``snip_test``) and the test Postgres.
"""
import json
import time

import httpx
import pytest

from app.messaging import topology as T
from app.messaging.celery_app import celery_app
from app.messaging.envelope import is_valid_envelope, make_envelope
from app.messaging.publisher import emit, publish_click, publish_event, publish_to_dlq

pytestmark = pytest.mark.usefixtures("clean_queues")


def _mgmt(broker, path):
    with httpx.Client(auth=broker["auth"], timeout=10) as http:
        r = http.get(f"{broker['base']}{path}")
        r.raise_for_status()
        return r.json()


def _get_all(queue: str, wait: float = 2.0) -> list:
    """Drain a queue with basic_get; returns kombu messages (acked)."""
    out = []
    deadline = time.time() + wait
    with celery_app.connection_for_read() as conn, conn.channel() as ch:
        while True:
            msg = ch.basic_get(queue, no_ack=True)
            if msg is not None:
                out.append(msg)
                continue
            if out or time.time() > deadline:
                return out
            time.sleep(0.1)


def _envelope_of(msg) -> dict:
    body = json.loads(msg.body)
    return body[0][0]            # celery protocol 2: [args, kwargs, embed]



# topology

class TestTopology:
    def test_every_queue_exists_with_dead_letter_settings(self, broker):
        queues = {q["name"]: q for q in _mgmt(broker, f"/queues/{broker['vhost']}")}
        for work, dlq in T.DLQ_NAMES.items():
            assert work in queues and dlq in queues, (work, dlq)
            assert queues[work]["arguments"]["x-dead-letter-exchange"] == T.DLX_EXCHANGE      # FR-MQ7
            assert queues[work]["arguments"]["x-dead-letter-routing-key"] == dlq
            assert queues[work]["durable"] is True and queues[dlq]["durable"] is True

    def test_email_queue_is_a_priority_queue_with_a_ttl_retry_ladder(self, broker):
        queues = {q["name"]: q for q in _mgmt(broker, f"/queues/{broker['vhost']}")}
        assert queues["email.send"]["arguments"]["x-max-priority"] == 10
        ladder = {n: queues[n]["arguments"]["x-message-ttl"] for n, _ in T.EMAIL_RETRY_QUEUES}
        assert ladder == {"email.send.retry.10s": 10_000, "email.send.retry.1m": 60_000, "email.send.retry.10m": 600_000}
        for name, _ in T.EMAIL_RETRY_QUEUES:                       # they loop back into email.send
            assert queues[name]["arguments"]["x-dead-letter-routing-key"] == "email.send"

    def test_exchanges_exist_and_are_durable(self, broker):
        ex = {e["name"]: e for e in _mgmt(broker, f"/exchanges/{broker['vhost']}")}
        assert ex["snip.clicks"]["type"] == "direct" and ex["snip.events"]["type"] == "topic"
        assert ex["snip.dlx"]["type"] == "direct"
        assert all(ex[n]["durable"] for n in ("snip.clicks", "snip.events", "snip.dlx"))

    def test_declaring_twice_is_harmless(self):
        from app.messaging.celery_app import declare_all

        declare_all()
        declare_all()



# envelope + routing

class TestEnvelopeAndRouting:
    def test_envelope_has_the_five_fields_and_a_ulid(self):
        e = make_envelope("link.shared", "11111111-1111-1111-1111-111111111111", {"link_id": "x"})
        assert is_valid_envelope(e)
        assert len(e["event_id"]) == 26 and e["type"] == "link.shared" and e["payload"] == {"link_id": "x"}
        assert make_envelope("a.b", None, event_id=e["event_id"])["event_id"] == e["event_id"]
        assert not is_valid_envelope({"type": "x"})

    def test_one_event_reaches_only_the_queues_bound_to_it(self):
        emit("link.shared", "c-1", {"link": "l-1"})
        emit("user.invited", "c-1", {"email": "a@acme.in"})
        assert _get_all("email.send", wait=0.3) == []          # mail is a command, never a raw event
        assert {_envelope_of(m)["type"] for m in _get_all("notify.inapp")} == {"link.shared"}
        assert {_envelope_of(m)["type"] for m in _get_all("audit.write")} == {"link.shared", "user.invited"}   # '#'
        assert _get_all("sessions.revoke", wait=0.3) == [] and _get_all("clicks.write", wait=0.3) == []

    def test_the_email_queue_hears_no_events_at_all(self, broker):
        bindings = _mgmt(broker, f"/exchanges/{broker['vhost']}/snip.events/bindings/source")
        assert "email.send" not in {b["destination"] for b in bindings}

    def test_user_disabled_goes_to_the_session_revoker_and_in_app(self):
        emit("user.disabled", "c-1", {"user_id": "u-1"})
        assert len(_get_all("sessions.revoke")) == 1
        assert len(_get_all("notify.inapp")) == 1

    def test_clicks_use_their_own_exchange(self):
        publish_click(make_envelope("click.recorded", "c-1", {"link_id": "l-1"}))
        assert len(_get_all("clicks.write")) == 1
        assert _get_all("audit.write", wait=0.3) == []

    def test_messages_are_persistent_json_with_the_event_id_as_task_id(self):
        env = emit("report.ready", "c-1", {"report": "r-1"})
        msg = _get_all("notify.inapp")[0]
        assert msg.properties["delivery_mode"] == 2
        assert msg.headers["id"] == env["event_id"] and msg.headers["task"] == "snip.event"
        assert msg.content_type == "application/json"

    def test_security_mail_overtakes_bulk_mail(self):
        """FR-N3: priority 9 (OTP, reset) is delivered before earlier priority-1 mail."""
        from app.messaging.publisher import EMAIL_TASK, publish_to_queue
        for i in range(5):
            publish_to_queue(EMAIL_TASK, "email.send", make_envelope("email.send", "c-1", {"n": i}), priority=1)
        publish_to_queue(EMAIL_TASK, "email.send", make_envelope("email.send", "c-1", {"who": "me"}), priority=9)
        first = _envelope_of(_get_all("email.send")[0])
        assert first["payload"] == {"who": "me"}



# dead letters

class TestDeadLetters:
    def test_a_rejected_message_lands_in_the_dlq(self):
        publish_click(make_envelope("click.recorded", "c-1", {"link_id": "l-1"}))
        with celery_app.connection_for_read() as conn, conn.channel() as ch:
            msg = ch.basic_get("clicks.write", no_ack=False)
            assert msg is not None
            ch.basic_reject(msg.delivery_tag, requeue=False)
        dead = _get_all("clicks.write.dlq")
        assert len(dead) == 1 and _envelope_of(dead[0])["type"] == "click.recorded"

    def test_parking_a_message_records_the_failure_reason_in_a_header(self):
        env = make_envelope("password.reset_requested", "c-1", {"to": "a@acme.in"})
        publish_to_dlq("snip.event", T.EMAIL_QUEUE, env, "550 mailbox unavailable")
        dead = _get_all("email.dlq")
        assert len(dead) == 1
        assert dead[0].headers["x-failure-reason"] == "550 mailbox unavailable"
        assert _envelope_of(dead[0])["event_id"] == env["event_id"]



# idempotent consumer

@pytest.fixture()
def counter_table(su):
    cur = su.cursor()
    cur.execute("DROP TABLE IF EXISTS test_effects")
    cur.execute("CREATE TABLE test_effects (event_id text, note text)")
    cur.execute("GRANT ALL ON test_effects TO snip_app")
    yield su
    cur.execute("DROP TABLE IF EXISTS test_effects")


def _effects(su):
    cur = su.cursor()
    cur.execute("SELECT count(*) FROM test_effects")
    return cur.fetchone()[0]


class TestIdempotentConsumer:
    def _work(self, session, envelope):
        from sqlalchemy import text
        session.execute(text("INSERT INTO test_effects VALUES (:e, 'did it')"), {"e": envelope["event_id"]})

    def test_same_event_twice_has_one_effect(self, counter_table):
        from app.messaging.decorators import DUPLICATE, PROCESSED, run_idempotent

        env = make_envelope("link.shared", "11111111-1111-1111-1111-111111111111", {})
        assert run_idempotent("notify", env, self._work) == PROCESSED
        assert run_idempotent("notify", env, self._work) == DUPLICATE
        assert _effects(counter_table) == 1

    def test_two_consumers_each_act_once_on_the_same_event(self, counter_table):
        from app.messaging.decorators import run_idempotent

        env = make_envelope("link.shared", "11111111-1111-1111-1111-111111111111", {})
        run_idempotent("email", env, self._work)
        run_idempotent("notify", env, self._work)
        run_idempotent("email", env, self._work)
        assert _effects(counter_table) == 2

    def test_a_failing_handler_leaves_no_marker_so_the_retry_does_the_work(self, counter_table):
        from app.messaging.decorators import PROCESSED, run_idempotent

        env = make_envelope("link.shared", "11111111-1111-1111-1111-111111111111", {})

        def boom(session, envelope):
            self._work(session, envelope)
            raise RuntimeError("smtp down")

        with pytest.raises(RuntimeError):
            run_idempotent("email", env, boom)
        assert _effects(counter_table) == 0                       # the half-done work was rolled back too
        assert run_idempotent("email", env, self._work) == PROCESSED
        assert _effects(counter_table) == 1

    def test_the_decorator_form(self, counter_table):
        from app.messaging.decorators import DUPLICATE, PROCESSED, idempotent

        @idempotent("decorated")
        def handler(session, envelope):
            self._work(session, envelope)

        env = make_envelope("link.shared", "11111111-1111-1111-1111-111111111111", {})
        assert handler(env) == PROCESSED and handler(env) == DUPLICATE
        assert handler.consumer_name == "decorated"

    def test_a_malformed_message_is_refused(self):
        from app.messaging.decorators import run_idempotent
        with pytest.raises(ValueError):
            run_idempotent("x", {"nope": 1}, lambda s, e: None)

    def test_replaying_a_thousand_processed_events_changes_nothing(self, counter_table):
        """A small version of AC16 (the 5,000-message replay comes with the click writer)."""
        from app.messaging.decorators import DUPLICATE, run_idempotent

        envs = [make_envelope("x.y", "11111111-1111-1111-1111-111111111111", {"i": i}) for i in range(100)]
        for e in envs:
            run_idempotent("replay", e, self._work)
        assert _effects(counter_table) == 100
        assert {run_idempotent("replay", e, self._work) for e in envs} == {DUPLICATE}
        assert _effects(counter_table) == 100



# outbox

class TestOutbox:
    def _session(self):
        from app.database.connection import SessionLocal
        return SessionLocal()

    def test_event_is_not_published_until_the_transaction_commits_and_the_relay_runs(self, su):
        from app.messaging.outbox import add_event, relay_once

        db = self._session()
        env = add_event(db, "link.shared", "11111111-1111-1111-1111-111111111111", {"link": "l-1"})
        db.commit()
        db.close()
        assert _get_all("notify.inapp", wait=0.3) == []             # committed, but nothing sent yet

        assert relay_once() == 1
        assert [_envelope_of(m)["event_id"] for m in _get_all("notify.inapp")] == [env["event_id"]]
        cur = su.cursor()
        cur.execute("SELECT published_at IS NOT NULL FROM outbox WHERE event_id = %s", (env["event_id"],))
        assert cur.fetchone()[0] is True
        assert relay_once() == 0                                     # already published: not sent again

    def test_a_rolled_back_change_publishes_nothing(self, su):
        from app.messaging.outbox import add_event, relay_once

        db = self._session()
        add_event(db, "link.shared", "11111111-1111-1111-1111-111111111111", {})
        db.rollback()                                               # the business change failed
        db.close()
        assert relay_once() == 0
        assert _get_all("audit.write", wait=0.3) == []

    def test_if_the_broker_is_down_the_rows_stay_queued_and_go_out_later(self, su, monkeypatch):
        import app.messaging.outbox as outbox

        db = self._session()
        env = outbox.add_event(db, "user.invited", "11111111-1111-1111-1111-111111111111", {"email": "a@acme.in"})
        db.commit()
        db.close()

        real = outbox.publish_event
        monkeypatch.setattr(outbox, "publish_event", lambda *a, **k: (_ for _ in ()).throw(ConnectionError("broker down")))
        with pytest.raises(ConnectionError):
            outbox.relay_once()
        cur = su.cursor()
        cur.execute("SELECT published_at FROM outbox WHERE event_id = %s", (env["event_id"],))
        assert cur.fetchone()[0] is None                             # nothing lost

        monkeypatch.setattr(outbox, "publish_event", real)           # broker is back
        assert outbox.relay_once() == 1
        assert [_envelope_of(m)["event_id"] for m in _get_all("audit.write")] == [env["event_id"]]



# a real Celery worker: the same event delivered twice, acted on once

class TestWorkerEndToEnd:
    def test_duplicate_delivery_has_one_effect(self, counter_table):
        from celery.contrib.testing.worker import start_worker

        from app.messaging.decorators import idempotent

        @idempotent("e2e")
        def handler(session, envelope):
            from sqlalchemy import text
            session.execute(text("INSERT INTO test_effects VALUES (:e, 'worker')"), {"e": envelope["event_id"]})

        @celery_app.task(name="snip.test.event", bind=True)
        def on_event(self, envelope):
            return handler(envelope)

        env = make_envelope("report.ready", "11111111-1111-1111-1111-111111111111", {"report": "r-1"})
        for _ in range(2):                                          # at-least-once: the broker may deliver twice
            celery_app.send_task("snip.test.event", args=[env], task_id=env["event_id"],
                                 exchange=T.EVENTS_EXCHANGE, routing_key="report.ready")

        with start_worker(celery_app, pool="solo", queues=["notify.inapp"], perform_ping_check=False,
                          loglevel="WARNING", shutdown_timeout=15):
            deadline = time.time() + 15
            while time.time() < deadline and _effects(counter_table) < 1:
                time.sleep(0.2)
            time.sleep(1.0)                                         # give the duplicate time to be (not) applied

        assert _effects(counter_table) == 1
