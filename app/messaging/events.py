"""
Publishing domain events from the API .

``record_event(db, ...)`` writes the event to the ``outbox`` table in the SAME transaction as the business
change. When that transaction commits, the events are published at once (best effort); if RabbitMQ is down they
stay in the outbox and the relay job (``python -m app.jobs.outbox_relay --loop 5``) publishes them later. So an
event is never published for a change that rolled back, and never lost for one that committed.

Events carry no secrets: nothing in them is a code, a token or a link that signs a person in, because the audit
queue hears every event.
"""
import logging

from sqlalchemy import event
from sqlalchemy.orm import Session

from app.messaging.outbox import add_event, relay_once

logger = logging.getLogger("SNIP.events")


def record_event(db: Session, event_type: str, company_id, payload: dict | None = None,
                 event_id: str | None = None) -> dict:
    envelope = add_event(db, event_type, company_id, payload, event_id=event_id)
    db.info["flush_outbox"] = True
    return envelope


def publish_pending() -> None:
    """Publish what the outbox holds right now. Never raises: the relay job is the safety net."""
    try:
        relay_once()
    except Exception as exc:
        logger.warning("events stay in the outbox until the relay runs (%s)", type(exc).__name__)


@event.listens_for(Session, "after_commit")
def _publish_after_commit(session: Session) -> None:
    if session.info.pop("flush_outbox", False):
        publish_pending()
