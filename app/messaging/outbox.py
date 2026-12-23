"""
Transactional outbox : an event that must accompany a database
change (link shared, user invited) is written to ``outbox`` in the SAME
transaction as the change, and a relay publishes it afterwards. A crash between
commit and publish therefore loses nothing: the row is still there and the
relay picks it up. Publishing can happen twice (relay crash after publish,
before marking) which is fine because every consumer is idempotent.
"""
import json
import logging
import time

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.database.connection import SessionLocal
from app.messaging import delay
from app.messaging.envelope import make_envelope
from app.messaging.publisher import EMAIL_TASK, REPORT_TASK, publish_event, publish_to_queue
from app.messaging.topology import EMAIL_QUEUE, REPORTS_QUEUE

logger = logging.getLogger("SNIP.outbox")


def add_event(db: Session, event_type: str, company_id, payload: dict | None = None,
              priority: int | None = None, event_id: str | None = None) -> dict:
    """Write the event with the caller's pending changes; nothing is published yet."""
    envelope = make_envelope(event_type, company_id, payload, event_id=event_id)
    db.execute(
        text(
            "INSERT INTO public.outbox (event_id, type, payload, priority) "
            "VALUES (:event_id, :type, CAST(:payload AS jsonb), :priority)"
        ),
        {"event_id": envelope["event_id"], "type": event_type,
         "payload": json.dumps(envelope, default=str), "priority": priority},
    )
    return envelope


def relay_once(batch_size: int = 100) -> int:
    """Publish unpublished rows oldest first. Returns how many were published."""
    session = SessionLocal()
    published = 0
    try:
        rows = session.execute(
            text(
                "SELECT id, type, payload, priority FROM public.outbox WHERE published_at IS NULL "
                "ORDER BY id LIMIT :n FOR UPDATE SKIP LOCKED"
            ),
            {"n": batch_size},
        ).mappings().all()
        for row in rows:
            if row["type"] == "email.send":                      # mail commands go straight to their queue
                publish_to_queue(EMAIL_TASK, EMAIL_QUEUE, row["payload"], priority=row["priority"])
            elif row["type"] in ("share.delay", "trash.delay"):  # a delayed message starts in its first bucket
                delay.schedule(row["payload"], time.time())
            elif row["type"] == "report.requested":              # so do report build requests
                publish_to_queue(REPORT_TASK, REPORTS_QUEUE, row["payload"])
            else:
                publish_event(row["payload"], priority=row["priority"])
            session.execute(text("UPDATE public.outbox SET published_at = now() WHERE id = :id"), {"id": row["id"]})
            published += 1
        session.commit()
        return published
    except Exception:
        session.rollback()
        logger.exception("outbox relay failed after %s rows; the rest stay queued", published)
        raise
    finally:
        session.close()
