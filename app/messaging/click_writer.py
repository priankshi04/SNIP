"""
The click writer : consumes ``clicks.write`` in batches of up to 200, inserts
them with ONE statement, commits, and only then acknowledges the whole batch.

Run it with a prefetch of at least the batch size, otherwise batches stay small:

    celery -A app.messaging.celery_app worker -P solo -Q clicks.write --prefetch-multiplier 200 -l INFO

Safety:
* the task is ``acks_late``; celery-batches acknowledges only after the function returns,
  which is after the COMMIT. ``kill -9`` mid-batch leaves the messages unacknowledged and
  the broker redelivers them .
* ``clicks.event_id`` is unique and the insert skips known ids, so a redelivered or replayed
  message adds no row .
* A database outage re-queues the batch (same event ids) after a pause instead of losing it.
  A message that fails for any other reason is parked in ``clicks.write.dlq`` with the reason.
"""
import json
import logging
import time

from celery_batches import Batches
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, InterfaceError, OperationalError

from app.core.config import settings
from app.database.connection import SessionLocal
from app.messaging.celery_app import celery_app
from app.messaging.envelope import is_valid_envelope
from app.messaging.publisher import CLICK_TASK, publish_click, publish_to_dlq
from app.messaging.topology import CLICKS_QUEUE

logger = logging.getLogger("SNIP.clickwriter")

REQUEUE_PAUSE_SECONDS = 2.0


def _count_for_spikes(envelopes: list[dict]) -> None:
    """Per link, per minute counters for the link.spike detector. Best effort: a Redis hiccup never loses a click."""
    try:
        from datetime import datetime

        from app.services import spike_service

        items = []
        for e in envelopes:
            p = e.get("payload", {})
            if p.get("link_id") and e.get("company_id"):
                at = datetime.fromisoformat(p["clicked_at"]).timestamp() if p.get("clicked_at") else time.time()
                items.append((p["link_id"], str(e["company_id"]), at))
        spike_service.count_clicks(items)
    except Exception:
        logger.debug("spike counters not updated for this batch")


def _row(envelope: dict) -> dict:
    p = envelope.get("payload", {})
    return {"event_id": envelope["event_id"], "link_id": p.get("link_id"), "clicked_at": p.get("clicked_at"),
            "referrer": p.get("referrer"), "device": p.get("device"), "ip_hash": p.get("ip_hash")}


def insert_clicks(envelopes: list[dict]) -> int:
    """One multi-row INSERT, one COMMIT. Returns how many NEW rows were stored."""
    if not envelopes:
        return 0
    session = SessionLocal()
    try:
        stored = session.execute(
            text("SELECT public.record_clicks(CAST(:events AS jsonb))"),
            {"events": json.dumps([_row(e) for e in envelopes])},
        ).scalar()
        session.commit()
        return int(stored or 0)
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def _is_outage(exc: Exception) -> bool:
    return isinstance(exc, (OperationalError, InterfaceError)) or (
        isinstance(exc, DBAPIError) and exc.connection_invalidated
    )


def process_batch(envelopes: list[dict]) -> int:
    """Insert a batch; never lets a message disappear. Returns rows newly stored."""
    good = [e for e in envelopes if is_valid_envelope(e)]
    for bad in (e for e in envelopes if not is_valid_envelope(e)):
        logger.error("click message without a valid envelope parked in the DLQ")
        publish_to_dlq(CLICK_TASK, CLICKS_QUEUE, {"event_id": "invalid", "type": "click.invalid",
                       "company_id": None, "occurred_at": "", "payload": {"raw": str(bad)[:500]}},
                       "not a valid envelope")
    try:
        stored = insert_clicks(good)
        _count_for_spikes(good)
        return stored
    except Exception as exc:
        if _is_outage(exc):
            logger.error("database unavailable; re-queueing %s clicks", len(good))
            for e in good:
                publish_click(e)                       # same event_id: safe if it is later stored twice
            time.sleep(REQUEUE_PAUSE_SECONDS)
            return 0
        logger.exception("batch insert failed; trying the %s clicks one by one", len(good))
        stored = 0
        for e in good:
            try:
                stored += insert_clicks([e])
            except Exception as single:
                logger.error("click %s parked in the DLQ: %s", e["event_id"], single)
                publish_to_dlq(CLICK_TASK, CLICKS_QUEUE, e, f"{type(single).__name__}: {single}")
        return stored


@celery_app.task(
    base=Batches, name=CLICK_TASK, flush_every=settings.CLICK_BATCH_SIZE, flush_interval=1,
    acks_late=True, ignore_result=True,
)
def write_clicks(requests):
    envelopes = [r.args[0] for r in requests]
    stored = process_batch(envelopes)
    logger.info("click batch: %s received, %s new rows", len(envelopes), stored)
    return stored
