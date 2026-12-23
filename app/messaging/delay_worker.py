"""
The delay worker: reads ``delay.relay`` (where the buckets of ``delay.py`` dead-letter) and either sends the message on
into the next bucket or, when it is due, fires the real event.

    celery -A app.messaging.celery_app worker -P solo -Q delay.relay -l INFO

Two kinds of delayed message exist:

* ``share.delay`` -> ``share.expiring`` one day before a share ends. Firing writes the event to the outbox in
  the same transaction as the "already fired" marker, so a message delivered twice fires once, and it first asks
  the database whether the share still deserves the notice (removed, re-dated, expired, link deleted, Viewer disabled: no
  notice).
* ``trash.delay`` -> the erase of a link that spent 30 days in Trash. It never fires early, and the erase
  itself skips a link that was restored (``erase_trashed_link`` only deletes a row whose ``deleted_at`` still equals the
  one the message was scheduled for).
"""
import logging
import time
from sqlalchemy import text

from app.services import link_cache

from app.messaging.celery_app import celery_app
from app.messaging.decorators import DUPLICATE, run_idempotent
from app.messaging.delay import DELAY_RELAY_QUEUE, DELAY_TASK, publish_hop
from app.messaging.envelope import is_valid_envelope
from app.messaging.events import record_event
from app.messaging.publisher import publish_to_dlq

logger = logging.getLogger("SNIP.delayworker")

FIRED, HOPPED, SKIPPED, FAILED = "fired", "hopped", "skipped", "failed"


def _fire(db, envelope: dict) -> None:
    event = envelope["payload"]["event"]
    active = db.execute(
        text("SELECT public.link_share_active(CAST(:s AS uuid), CAST(:e AS timestamptz))"),
        {"s": event["share_id"], "e": event["ends_at"]},
    ).scalar()
    if not active:
        logger.info("share %s no longer needs a notice", event["share_id"])
        return
    # the id is derived from the delay message, so the event itself is also the same however often this runs
    record_event(db, "share.expiring", envelope["company_id"], event, event_id=f"{envelope['event_id']}-due")


def _erase(db, envelope: dict) -> None:
    event = envelope["payload"]["event"]
    code = db.execute(
        text("SELECT public.erase_trashed_link(CAST(:l AS uuid), CAST(:d AS timestamptz))"),
        {"l": event["link_id"], "d": event["deleted_at"]},
    ).scalar()
    if code is None:
        logger.info("link %s was restored or already erased: nothing to erase", event["link_id"])
        return
    logger.info("link %s erased after its time in Trash", event["link_id"])
    link_cache.invalidate(code)                      # the cached "410 Gone" copy must not outlive the link: it is a 404 now


def handle_relay(envelope: dict, now: float | None = None) -> str:
    if not is_valid_envelope(envelope) or "due_at" not in envelope.get("payload", {}):
        logger.error("delay message without a valid envelope parked in the DLQ")
        publish_to_dlq(DELAY_TASK, DELAY_RELAY_QUEUE, {"event_id": "invalid", "type": "delay.invalid", "company_id": None,
                                                         "occurred_at": "", "payload": {"raw": str(envelope)[:500]}},
                       "not a valid delay envelope")
        return FAILED
    now = now if now is not None else time.time()
    is_trash = envelope["type"] == "trash.delay"
    if publish_hop(envelope, now, never_early=is_trash):
        return HOPPED
    consumer, work = ("delay_trash_erase", _erase) if is_trash else ("delay_share_expiring", _fire)
    result = run_idempotent(consumer, envelope, work)
    return SKIPPED if result == DUPLICATE else FIRED


@celery_app.task(name=DELAY_TASK, acks_late=True, acks_on_failure_or_timeout=False, ignore_result=True)
def relay_delayed(envelope):
    return handle_relay(envelope)
