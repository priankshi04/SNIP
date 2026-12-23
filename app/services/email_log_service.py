#Admin "Email log": list, "Retry now" and "Retry all failed".
import json
import logging

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.messaging.dlq import drop_from_dlq
from app.messaging.publisher import EMAIL_TASK, publish_to_queue
from app.messaging.topology import DLQ_NAMES, EMAIL_QUEUE
from app.models.email_log import EmailLog
from app.models.user import User

logger = logging.getLogger("SNIP.emaillog")


def to_response(row: EmailLog) -> dict:
    return {
        "id": row.id, "event_id": row.event_id, "to": row.recipient, "template": row.template,
        "priority": row.priority, "attempt": row.attempt, "max_attempts": settings.EMAIL_MAX_ATTEMPTS,
        "last_response": row.last_response, "next_try_at": row.next_try_at, "status": row.status,
        "sent_at": row.sent_at, "created_at": row.created_at,
        "retryable": row.status == "failed" and row.payload is not None,
    }


def list_logs(db: Session, admin: User, status: str | None, limit: int, offset: int) -> dict:
    q = db.query(EmailLog).filter(EmailLog.tenant_id == admin.tenant_id)
    if status:
        q = q.filter(EmailLog.status == status)
    total = q.count()
    rows = q.order_by(EmailLog.created_at.desc(), EmailLog.id.desc()).offset(offset).limit(limit).all()
    failed = db.query(EmailLog).filter(EmailLog.tenant_id == admin.tenant_id, EmailLog.status == "failed").count()
    return {"total": total, "failed": failed, "limit": limit, "offset": offset,
            "items": [to_response(r) for r in rows]}


def _republish(rows: list[EmailLog]) -> None:
    for row in rows:
        envelope = row.payload if isinstance(row.payload, dict) else json.loads(row.payload)
        publish_to_queue(EMAIL_TASK, EMAIL_QUEUE, envelope, priority=row.priority)   # same event_id (FR-EM5)


def _retry(db: Session, rows: list[EmailLog]) -> int:
    if not rows:
        return 0
    for row in rows:                                            # mark first, so the worker's own update lands after
        row.status, row.attempt, row.next_try_at = "retrying", 0, None
    db.commit()
    try:
        _republish(rows)
    except Exception as exc:
        for row in rows:
            row.status = "failed"
        db.commit()
        logger.error("retry could not be published: %s", exc)
        raise HTTPException(status_code=503, detail="The message queue is unavailable. Try again in a moment.")
    drop_from_dlq(DLQ_NAMES[EMAIL_QUEUE], {r.event_id for r in rows})
    return len(rows)


def retry_one(db: Session, admin: User, log_id: int) -> dict:
    row = db.query(EmailLog).filter(EmailLog.id == log_id, EmailLog.tenant_id == admin.tenant_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Email not found")
    if row.status != "failed":
        raise HTTPException(status_code=409, detail="Only a failed email can be retried.")
    if row.payload is None:
        raise HTTPException(status_code=409,
                            detail="Sign-in codes and reset links are not re-sent. Ask the user to request a new one.")
    _retry(db, [row])
    db.refresh(row)
    return to_response(row)


def retry_all_failed(db: Session, admin: User) -> dict:
    rows = (db.query(EmailLog)
            .filter(EmailLog.tenant_id == admin.tenant_id, EmailLog.status == "failed", EmailLog.payload.isnot(None))
            .order_by(EmailLog.id).all())
    skipped = (db.query(EmailLog)
               .filter(EmailLog.tenant_id == admin.tenant_id, EmailLog.status == "failed", EmailLog.payload.is_(None))
               .count())
    return {"retried": _retry(db, rows), "skipped": skipped}
