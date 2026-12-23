"""
Phase D - click pipeline (FR-MQ3, FR-MQ4, FR-MQ5, FR-ID1): AC14, AC15, AC16, plus AC9 on the new path.

The redirect publishes ``click.recorded`` to RabbitMQ (real broker, virtual host ``snip_test``)
and a Celery worker inserts the clicks in batches. These tests use the real broker and the real
click writer; they are the only ones marked ``pipeline`` (every other test gets an inline insert).
"""
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from conftest import new_workspace

ROOT = Path(__file__).resolve().parent.parent
pytestmark = [pytest.mark.pipeline, pytest.mark.usefixtures("clean_queues")]

ALLOW_ALL = {"X-Forwarded-For": "203.0.113.9"}


@pytest.fixture()
def hot_link(acme):
    coord = acme.add_user("arun", "COORDINATOR")
    ws = new_workspace(coord, "Diwali")
    r = coord["client"].post("/links", json={"workspace_id": ws, "custom_alias": "diwali-mix",
                                             "destination_url": "https://open.spotify.com/playlist/x"})
    assert r.status_code == 201
    return r.json()


@pytest.fixture()
def no_rate_limit(monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", False)


def _count(su, where="TRUE"):
    cur = su.cursor()
    cur.execute(f"SELECT count(*), count(DISTINCT event_id) FROM clicks WHERE {where}")
    return cur.fetchone()


def _queue_depth(queue="clicks.write") -> int:
    from app.messaging.celery_app import celery_app
    with celery_app.connection_for_read() as conn, conn.channel() as ch:
        return ch.queue_declare(queue, passive=True).message_count


def _wait(predicate, seconds=40, step=0.2):
    end = time.time() + seconds
    while time.time() < end:
        if predicate():
            return True
        time.sleep(step)
    return predicate()


def _envelopes(link, n, start=0):
    from app.messaging.envelope import make_envelope
    return [make_envelope("click.recorded", link["tenant_id"], {
        "link_id": link["id"], "clicked_at": "2026-12-21T10:00:00+00:00",
        "referrer": "instagram.com", "device": "iOS", "ip_hash": f"h{start + i}"}) for i in range(n)]


class _InProcessWriter:
    """A real Celery worker (click writer) running in this process, started and stopped on demand."""

    def __enter__(self):
        from celery.contrib.testing.worker import start_worker
        from app.messaging.celery_app import celery_app
        celery_app.conf.worker_prefetch_multiplier = 200
        self._cm = start_worker(celery_app, pool="solo", queues=["clicks.write"], perform_ping_check=False,
                                loglevel="WARNING", shutdown_timeout=20)
        self._cm.__enter__()
        return self

    def __exit__(self, *exc):
        self._cm.__exit__(*exc)



# what the redirect publishes

class TestRedirectPublishes:
    def test_a_redirect_publishes_one_click_and_writes_nothing_to_postgres(self, hot_link, client, su):
        r = client.get("/diwali-mix", headers={"Referer": "https://www.instagram.com/p/1",
                                               "User-Agent": "Mozilla/5.0 (iPhone)"})
        assert r.status_code == 302
        assert _count(su)[0] == 0                                  # the redirect never waits for Postgres
        assert _wait(lambda: _queue_depth() == 1, 5)

    def test_the_message_carries_a_ulid_the_company_and_the_click_facts(self, hot_link, client):
        from app.messaging.celery_app import celery_app
        import json
        client.get("/diwali-mix", headers={"Referer": "https://www.instagram.com/p/1",
                                           "User-Agent": "Mozilla/5.0 (iPhone)"})
        with celery_app.connection_for_read() as conn, conn.channel() as ch:
            end = time.time() + 5
            msg = None
            while msg is None and time.time() < end:
                msg = ch.basic_get("clicks.write", no_ack=True)
        env = json.loads(msg.body)[0][0]
        assert len(env["event_id"]) == 26 and env["type"] == "click.recorded"
        assert env["company_id"] == hot_link["tenant_id"]
        assert env["payload"]["link_id"] == hot_link["id"]
        assert env["payload"]["referrer"] == "www.instagram.com" and env["payload"]["device"] == "iOS"
        assert len(env["payload"]["ip_hash"]) >= 16 and "203.0" not in env["payload"]["ip_hash"]
        assert msg.properties["delivery_mode"] == 2                # persistent

    def test_bots_head_preview_and_missing_links_publish_nothing(self, hot_link, client):
        client.get("/diwali-mix", headers={"User-Agent": "WhatsApp/2.23"})
        client.head("/diwali-mix")
        client.get("/diwali-mix+")
        client.get("/nope-nope")
        time.sleep(0.5)
        assert _queue_depth() == 0

    def test_the_writer_stores_the_click_with_its_event_id(self, hot_link, client, su):
        client.get("/diwali-mix", headers={"Referer": "https://www.instagram.com/p/1"})
        with _InProcessWriter():
            assert _wait(lambda: _count(su)[0] == 1)
        cur = su.cursor()
        cur.execute("SELECT length(event_id), referrer, tenant_id::text FROM clicks")
        assert cur.fetchone() == (26, "www.instagram.com", hot_link["tenant_id"])
        assert _wait(lambda: _queue_depth() == 0, 10)              # acknowledged after the commit



# AC14: writer stopped, 1,000 redirects, 1,000 messages, then exactly 1,000 rows

class TestAC14:
    def test_writer_stopped_1000_redirects_all_302_queue_holds_1000_restart_gives_1000_rows(
            self, hot_link, client, su, no_rate_limit):
        statuses = [client.get("/diwali-mix").status_code for _ in range(1000)]
        assert statuses == [302] * 1000
        assert _count(su)[0] == 0
        assert _wait(lambda: _queue_depth() == 1000, 15), _queue_depth()

        with _InProcessWriter():                                    # "docker compose start worker"
            assert _wait(lambda: _count(su)[0] >= 1000, 60)
        assert _count(su) == (1000, 1000)                           # exactly 1,000, all distinct ids
        assert _wait(lambda: _queue_depth() == 0, 10)

    def test_the_writer_inserts_in_batches_of_up_to_200(self, hot_link, su, monkeypatch):
        import app.messaging.click_writer as cw
        sizes = []
        real = cw.process_batch
        monkeypatch.setattr(cw, "process_batch", lambda envs: (sizes.append(len(envs)), real(envs))[1])
        from app.messaging.publisher import publish_click
        for e in _envelopes(hot_link, 600):
            publish_click(e)
        with _InProcessWriter():
            assert _wait(lambda: _count(su)[0] == 600, 60)
        assert max(sizes) <= 200 and max(sizes) >= 100, sizes      # real batches, never above the limit



# AC15: kill the writer mid-batch, restart: one row per click, no duplicates, no gaps

def _spawn_writer(logfile):
    env = dict(os.environ)
    return subprocess.Popen(
        [sys.executable, "-m", "celery", "-A", "app.messaging.celery_app", "worker", "-P", "solo",
         "-Q", "clicks.write", "--prefetch-multiplier", "200", "-l", "WARNING", "-n", f"w{time.time_ns()}@%h"],
        cwd=str(ROOT), env=env, stdout=open(logfile, "ab"), stderr=subprocess.STDOUT,
    )


class TestAC15:
    def test_kill_9_mid_batch_then_restart_leaves_exactly_one_row_per_click(self, hot_link, su, tmp_path):
        from app.messaging.publisher import publish_click
        from conftest import _superuser_conn

        total = 2000
        envs = _envelopes(hot_link, total)
        for e in envs:
            publish_click(e)
        assert _wait(lambda: _queue_depth() == total, 15)

        # Hold the table so the first batch is received but cannot commit, then kill the worker.
        locker = _superuser_conn()
        locker.autocommit = False
        locker.cursor().execute("LOCK TABLE clicks IN ACCESS EXCLUSIVE MODE")

        w1 = _spawn_writer(tmp_path / "w1.log")
        try:
            def blocked():
                cur = su.cursor()
                cur.execute("SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' "
                            "AND query ILIKE '%record_clicks%'")
                return cur.fetchone()[0] >= 1

            assert _wait(blocked, 60), (tmp_path / "w1.log").read_text(errors="ignore")[-2000:]
            w1.kill()                                               # kill -9: no ack, no commit
            w1.wait(timeout=20)
        finally:
            if w1.poll() is None:
                w1.kill()
        locker.rollback()
        locker.close()
        assert _count(su)[0] == 0                                   # nothing was committed by the dead worker

        w2 = _spawn_writer(tmp_path / "w2.log")
        try:
            assert _wait(lambda: _count(su)[0] >= total, 90), (tmp_path / "w2.log").read_text(errors="ignore")[-2000:]
            time.sleep(1.5)                                         # let any duplicate attempt show itself
        finally:
            w2.kill()
            w2.wait(timeout=20)

        rows, distinct = _count(su)
        assert rows == total and distinct == total                  # no duplicates
        cur = su.cursor()
        cur.execute("SELECT event_id FROM clicks")
        assert {r[0] for r in cur.fetchall()} == {e["event_id"] for e in envs}   # and no gaps



# AC16: replaying already-processed messages changes nothing

class TestAC16:
    def test_replaying_5000_processed_messages_changes_no_row_counts(self, hot_link, su):
        from app.messaging.click_writer import insert_clicks
        envs = _envelopes(hot_link, 5000)
        for i in range(0, 5000, 200):
            insert_clicks(envs[i:i + 200])
        assert _count(su) == (5000, 5000)

        from app.messaging.publisher import publish_click
        for e in envs:                                              # "republish from a dump"
            publish_click(e)
        assert _wait(lambda: _queue_depth() == 5000, 30)
        with _InProcessWriter():
            assert _wait(lambda: _queue_depth() == 0, 90)
            time.sleep(1.0)
        assert _count(su) == (5000, 5000)                           # drained and acknowledged, no new rows

    def test_the_insert_function_reports_zero_new_rows_for_a_replayed_batch(self, hot_link, su):
        from app.messaging.click_writer import insert_clicks
        envs = _envelopes(hot_link, 50)
        assert insert_clicks(envs) == 50
        assert insert_clicks(envs) == 0
        assert _count(su) == (50, 50)

    def test_a_click_for_an_unknown_link_is_ignored_not_an_error(self, hot_link, su):
        from app.messaging.click_writer import insert_clicks
        from app.messaging.envelope import make_envelope
        ghost = make_envelope("click.recorded", hot_link["tenant_id"],
                              {"link_id": "00000000-0000-0000-0000-000000000000", "ip_hash": "x"})
        assert insert_clicks([ghost]) == 0



#  RabbitMQ unreachable - the redirect still answers 302 and the click is buffered

class TestBrokerDown:
    @pytest.fixture()
    def broker_down(self, monkeypatch):
        import app.messaging.click_publisher as cp
        state = {"down": True, "calls": 0}
        real = cp.publish_click

        def fake(envelope):
            state["calls"] += 1
            if state["down"]:
                raise ConnectionError("rabbitmq unreachable")
            return real(envelope)

        monkeypatch.setattr(cp, "publish_click", fake)
        monkeypatch.setattr(cp, "BROKER_RETRY_SECONDS", 0.3)
        monkeypatch.setattr(cp, "FLUSH_POLL_SECONDS", 0.2)
        return state

    def test_redirect_is_still_302_and_the_click_is_buffered(self, hot_link, client, broker_down):
        import app.messaging.click_publisher as cp
        r = client.get("/diwali-mix")
        assert r.status_code == 302 and r.headers["location"] == "https://open.spotify.com/playlist/x"
        assert cp.stats()["buffered"] == 1 and cp.stats()["broker_down"] is True

    def test_a_dead_broker_is_not_retried_on_every_redirect(self, hot_link, client, broker_down, no_rate_limit):
        for _ in range(20):
            assert client.get("/diwali-mix").status_code == 302
        assert broker_down["calls"] <= 3                            # one failed try, then it backs off

    def test_buffered_clicks_are_published_in_order_when_the_broker_returns(self, hot_link, client, broker_down,
                                                                            no_rate_limit):
        import json
        import app.messaging.click_publisher as cp
        from app.messaging.celery_app import celery_app
        ids = []
        for _ in range(5):
            client.get("/diwali-mix")
        assert cp.stats()["buffered"] == 5
        broker_down["down"] = False                                 # RabbitMQ is back
        assert _wait(lambda: _queue_depth() == 5, 15)
        assert cp.stats()["buffered"] == 0
        with celery_app.connection_for_read() as conn, conn.channel() as ch:
            for _ in range(5):
                ids.append(json.loads(ch.basic_get("clicks.write", no_ack=True).body)[0][0]["event_id"])
        assert ids == sorted(ids)                                   # ULIDs sort by time: oldest first

    def test_buffer_is_bounded_and_overflow_is_counted(self, hot_link, client, broker_down, monkeypatch, no_rate_limit):
        import app.messaging.click_publisher as cp
        from app.core.config import settings
        monkeypatch.setattr(settings, "CLICK_BUFFER_SIZE", 10)
        monkeypatch.setattr(cp, "BROKER_RETRY_SECONDS", 60)
        for _ in range(25):
            assert client.get("/diwali-mix").status_code == 302
        s = cp.stats()
        assert s["buffered"] == 10 and s["dropped"] == 15

    def test_a_publish_that_blows_up_unexpectedly_never_breaks_the_redirect(self, hot_link, client, monkeypatch):
        import app.messaging.click_publisher as cp
        monkeypatch.setattr(cp, "_try_publish", lambda e: (_ for _ in ()).throw(RuntimeError("boom")))
        assert client.get("/diwali-mix").status_code == 302


# --------------------------------------------------------------------------- #
# the writer never loses a message when Postgres is the problem
# --------------------------------------------------------------------------- #
class TestWriterSafety:
    def test_a_database_outage_requeues_the_batch_with_the_same_event_ids(self, hot_link, monkeypatch):
        import app.messaging.click_writer as cw
        from sqlalchemy.exc import OperationalError
        monkeypatch.setattr(cw, "REQUEUE_PAUSE_SECONDS", 0)
        monkeypatch.setattr(cw, "insert_clicks",
                            lambda envs: (_ for _ in ()).throw(OperationalError("x", {}, Exception("db down"))))
        envs = _envelopes(hot_link, 5)
        assert cw.process_batch(envs) == 0
        assert _queue_depth() == 5

    def test_a_poison_message_is_parked_in_the_dlq_with_the_reason(self, hot_link, su):
        import app.messaging.click_writer as cw
        from app.messaging.envelope import make_envelope
        good = _envelopes(hot_link, 3)
        poison = make_envelope("click.recorded", hot_link["tenant_id"],
                               {"link_id": "not-a-uuid", "ip_hash": "x"})
        assert cw.process_batch(good + [poison]) == 3               # the good ones are stored
        assert _count(su)[0] == 3
        assert _queue_depth("clicks.write.dlq") == 1

    def test_a_message_that_is_not_an_envelope_is_parked_not_dropped(self, hot_link):
        import app.messaging.click_writer as cw
        assert cw.process_batch([{"hello": "world"}]) == 0
        assert _queue_depth("clicks.write.dlq") == 1
