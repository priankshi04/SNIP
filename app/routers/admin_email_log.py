from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.dependencies import require_admin
from app.database.connection import get_db
from app.models.user import User
from app.services import email_log_service

router = APIRouter(prefix="/admin/email-log", tags=["Email log"])


@router.get("")
def list_email_log(
    status: str | None = Query(default=None, pattern="^(queued|retrying|sent|failed)$"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    return email_log_service.list_logs(db, admin, status, limit, offset)


@router.post("/retry-failed")
def retry_all_failed(db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    return email_log_service.retry_all_failed(db, admin)


@router.post("/{log_id}/retry")
def retry_email(log_id: int, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    return email_log_service.retry_one(db, admin, log_id)
