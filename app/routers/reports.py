from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.database.connection import get_db
from app.models.user import User
from app.services import minio_service
from app.services import report_service as svc
from fastapi import HTTPException

router = APIRouter(prefix="/reports", tags=["Reports"])


class ReportRequest(BaseModel):
    workspace_id: UUID | None = None
    kind: str = "analytics"
    start_date: date | None = None
    end_date: date | None = None
    format: str = "pdf"
    email_me: bool = False


class ScheduleRequest(BaseModel):
    workspace_id: UUID | None = None
    format: str = "pdf"
    range_days: int = 7
    weekday: int = 0           # 0 = Monday
    hour: int = 8
    minute: int = 0
    email_me: bool = False


@router.post("", status_code=202)
def request_report(
    body: ReportRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """ record the request, queue it, answer at once. The file is built in the background."""
    report = svc.create_report(db, user, kind=body.kind, workspace_id=body.workspace_id, start=body.start_date,
                               end=body.end_date, fmt=body.format, email_me=body.email_me)
    return {"id": str(report.id), "status": report.status}


@router.get("")
def list_reports(limit: int = Query(default=50, ge=1, le=100), offset: int = Query(default=0, ge=0),
                 db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return svc.list_reports(db, user, limit, offset)


@router.post("/schedules", status_code=201)
def create_schedule(body: ScheduleRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    s = svc.create_schedule(db, user, workspace_id=body.workspace_id, fmt=body.format, range_days=body.range_days,
                            weekday=body.weekday, hour=body.hour, minute=body.minute, email_me=body.email_me)
    return svc.schedule_to_response(s)


@router.get("/schedules")
def list_schedules(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return svc.list_schedules(db, user)


@router.delete("/schedules/{schedule_id}", status_code=204)
def delete_schedule(schedule_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    svc.delete_schedule(db, user, schedule_id)
    return Response(status_code=204)


@router.get("/{report_id}")
def get_report(report_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return svc.to_response(svc.get_report(db, user, report_id))


@router.post("/{report_id}/retry", status_code=202)
def retry_report(report_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """FR-RP4: "Try again" makes a new request with the same settings."""
    report = svc.retry_report(db, user, report_id)
    return {"id": str(report.id), "status": report.status}


@router.get("/{report_id}/download")
def download_report(report_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    report = svc.get_report(db, user, report_id)
    if report.status != "ready":
        raise HTTPException(status_code=409, detail="This report is not ready yet.")
    if svc.is_expired(report) or not report.file_key:
        raise HTTPException(status_code=410, detail="This download link has expired. Request the report again.")
    data = minio_service.download_report_file(report.file_key)
    if data is None:
        raise HTTPException(status_code=410, detail="The file is no longer available. Request the report again.")
    media = "application/pdf" if report.format == "pdf" else "text/csv; charset=utf-8"
    return Response(content=data, media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="{report.file_name}"',
                             "Cache-Control": "private, no-store"})
