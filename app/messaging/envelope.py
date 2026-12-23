"""Message envelope: event_id (ULID), type, company_id, occurred_at, payload."""
from datetime import datetime, timezone

from ulid import ULID

#share by both consumer and producer
def new_event_id() -> str:
    return str(ULID()) #A ULID starts with a timestamp, so ids sort by creation time


def make_envelope(event_type: str, company_id, payload: dict | None = None, event_id: str | None = None) -> dict:
    """A plain JSON-safe dict; the same event_id is reused when a message is retried or replayed."""
    return {
        "event_id": event_id or new_event_id(), #how a worker recognises a duplicate
        "type": event_type,
        "company_id": str(company_id) if company_id else None,
        "occurred_at": datetime.now(timezone.utc).isoformat(),
        "payload": payload or {},
    }


REQUIRED_KEYS = ("event_id", "type", "company_id", "occurred_at", "payload")


def is_valid_envelope(message) -> bool:
    return isinstance(message, dict) and all(k in message for k in REQUIRED_KEYS)
