from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.core.dependencies import require_admin
from app.models.user import User
from app.models.audit_log import AuditLog

from app.schemas.audit_logs import (
    AuditLogListResponse,
)

router = APIRouter(
    prefix="/admin/audit-logs",
    tags=["Audit Logs"],
)

#to get the audit logs
@router.get("", response_model=AuditLogListResponse)
def list_audit_logs(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    action: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    query = db.query(AuditLog).filter(AuditLog.tenant_id == current_user.tenant_id)

    if action:
        query = query.filter(AuditLog.action == action.upper())

    total = query.count()

    logs = (
        query.order_by(AuditLog.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "logs": logs,
    }
