"""
Decorators for consumers (the "Celery decorators"    ).

``@idempotent(consumer)``  : at-least-once delivery, exactly-once effect.
    BEGIN -> INSERT INTO processed_events(consumer, event_id) ON CONFLICT DO NOTHING
    -> 0 rows: duplicate, rollback, acknowledge  -> else do the work -> COMMIT -> acknowledge.
    The work and the "processed" marker commit together, so a crash between them
    can neither lose the work nor repeat it.

``@system_context``  gives the handler a database session that carries the
    event's company (and optionally a user and role), so row-level security
    still applies inside workers.
"""
import functools
import logging

from sqlalchemy import text

from app.database.connection import SessionLocal
from app.messaging.envelope import is_valid_envelope

logger = logging.getLogger("SNIP.consumer")

DUPLICATE = "duplicate"
PROCESSED = "processed"


def run_idempotent(consumer: str, envelope: dict, work, *, user_id=None, role: str = "SYSTEM"):
    """
    Run ``work(session, envelope)`` once per (consumer, event_id).
    Returns PROCESSED or DUPLICATE. Any exception rolls back everything,
    including the processed marker, so a retry will do the work again.
    """
    if not is_valid_envelope(envelope):
        raise ValueError("message is not a valid envelope")

    session = SessionLocal()
    session.info["tenant_id"] = envelope.get("company_id")
    session.info["user_id"] = user_id
    session.info["user_role"] = role
    try:
        inserted = session.execute(
            text(
                "INSERT INTO public.processed_events (consumer, event_id) VALUES (:c, :e) "
                "ON CONFLICT DO NOTHING"
            ),
            {"c": consumer, "e": envelope["event_id"]},
        ).rowcount
        if inserted == 0:
            session.rollback()
            logger.info("duplicate %s/%s acknowledged without work", consumer, envelope["event_id"])
            return DUPLICATE

        work(session, envelope)
        session.commit()
        return PROCESSED
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
# The second insert waits for the first transaction. If the first commits, the second sees a conflict and returns DUPLICATE.
# If the first rolls back, the second's insert succeeds and it does the work. Nothing is done twice and nothing is lost.

def idempotent(consumer: str, *, role: str = "SYSTEM"):
    """Decorate ``handler(session, envelope)``; the result is ``handler(envelope)``."""

    def decorator(handler):
        @functools.wraps(handler)
        def wrapper(envelope: dict, **kwargs):
            return run_idempotent(consumer, envelope, lambda s, e: handler(s, e, **kwargs), role=role)

        wrapper.consumer_name = consumer
        return wrapper

    return decorator
