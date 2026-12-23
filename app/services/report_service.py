"""
Report requests, listing, download and schedules (FR-RP1 .. FR-RP7). The slow part - querying clicks and
rendering the file - happens in the report worker; this module only records the request and queues it, so the
API answers in a few milliseconds (AC17).
"""
import logging
from datetime import date, datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.config import settings
from app.messaging.envelope import make_envelope
from app.messaging.outbox import add_event
from app.messaging.publisher import REPORT_TASK, publish_to_queue
from app.messaging.topology import REPORTS_QUEUE
from app.models.report import Report, ReportSchedule
from app.models.user import User
from app.services import link_service

logger = logging.getLogger("SNIP.reports")

REPORT_ROLES = ("COORDINATOR", "MEMBER", "VIEWER")
MAX_RANGE_DAYS = 366
KINDS = ("analytics", "links_export")
FORMATS = ("pdf", "csv")


def utcnow() -> datetime:
    """Every time rule in this module reads the clock here, so a test can freeze it."""
    return datetime.now(timezone.utc)


def _check_role(user: User) -> None:
    if user.role not in REPORT_ROLES or user.status != "ACTIVE":
        raise HTTPException(status_code=403, detail="Your role cannot request reports.")


def _validate(db: Session, user: User, kind: str, workspace_id, start: date | None, end: date | None, fmt: str):
    _check_role(user)
    if kind not in KINDS:
        raise HTTPException(status_code=422, detail="Unknown report type.")
    if fmt not in FORMATS or (kind == "links_export" and fmt != "csv"):
        raise HTTPException(status_code=422, detail="Choose PDF or CSV (list exports are CSV only).")
    if workspace_id:
        link_service.check_workspace_view_access(db, user, workspace_id)       # FR-RP5: the same read policy
    today = utcnow().date()
    if kind == "links_export":
        return today, today
    if start is None or end is None:
        raise HTTPException(status_code=422, detail="Choose a start and end date.")
    if end < start:
        raise HTTPException(status_code=422, detail="The end date must not be before the start date.")
    if (end - start).days + 1 > MAX_RANGE_DAYS:
        raise HTTPException(status_code=422, detail=f"A report covers at most {MAX_RANGE_DAYS} days.")
    return start, end


def publish_request(db: Session, report: Report) -> None:
    """Queue the build. If RabbitMQ is down the request waits in the outbox; the relay publishes it later."""
    envelope = make_envelope("report.requested", report.tenant_id, {"report_id": str(report.id)})
    try:
        publish_to_queue(REPORT_TASK, REPORTS_QUEUE, envelope)
    except Exception as exc:
        logger.warning("report %s waits in the outbox (%s)", report.id, type(exc).__name__)
        add_event(db, "report.requested", report.tenant_id, {"report_id": str(report.id)})
        db.commit()


def create_report(db: Session, user: User, *, kind: str = "analytics", workspace_id=None, start: date | None = None,
                  end: date | None = None, fmt: str = "pdf", email_me: bool = False) -> Report:
    start, end = _validate(db, user, kind, workspace_id, start, end, fmt)
    report = Report(tenant_id=user.tenant_id, requested_by=user.id, workspace_id=workspace_id, kind=kind,
                    range_start=start, range_end=end, format=fmt, email_me=email_me)
    db.add(report)
    db.commit()
    db.refresh(report)
    publish_request(db, report)
    return report


def retry_report(db: Session, user: User, report_id) -> Report:
    """FR-RP4: "Try again" creates a NEW request with the same settings."""
    old = get_report(db, user, report_id)
    if old.status != "failed":
        raise HTTPException(status_code=409, detail="Only a failed report can be tried again.")
    return create_report(db, user, kind=old.kind, workspace_id=old.workspace_id, start=old.range_start,
                         end=old.range_end, fmt=old.format, email_me=old.email_me)


def get_report(db: Session, user: User, report_id) -> Report:
    report = db.query(Report).filter(Report.id == report_id, Report.requested_by == user.id).first()
    if report is None:
        raise HTTPException(status_code=404, detail="Report not found.")
    return report


def is_expired(report: Report) -> bool:
    return report.expires_at is not None and utcnow() >= report.expires_at


def to_response(report: Report) -> dict:
    expired = is_expired(report)
    return {
        "id": report.id, "kind": report.kind, "format": report.format, "status": report.status,
        "progress": report.progress, "workspace_id": report.workspace_id,
        "range_start": report.range_start, "range_end": report.range_end, "email_me": report.email_me,
        "file_name": report.file_name, "file_size": report.file_size, "error": report.error,
        "attempt": report.attempt, "created_at": report.created_at, "finished_at": report.finished_at,
        "expires_at": report.expires_at, "expired": expired,
        "download_url": f"/reports/{report.id}/download" if report.status == "ready" and not expired else None,
        "scheduled": report.schedule_id is not None,
    }


def list_reports(db: Session, user: User, limit: int = 50, offset: int = 0) -> dict:
    _check_role(user)
    q = db.query(Report).filter(Report.requested_by == user.id)
    total = q.count()
    rows = q.order_by(Report.created_at.desc(), Report.id).offset(offset).limit(limit).all()
    return {"total": total, "limit": limit, "offset": offset, "items": [to_response(r) for r in rows]}


# --------------------------------------------------------------------------- schedules (FR-RP6)
def schedule_to_response(s: ReportSchedule) -> dict:
    return {"id": s.id, "workspace_id": s.workspace_id, "format": s.format, "range_days": s.range_days,
            "weekday": s.weekday, "hour": s.hour, "minute": s.minute, "email_me": s.email_me,
            "last_run_on": s.last_run_on, "created_at": s.created_at}


def create_schedule(db: Session, user: User, *, workspace_id, fmt: str, range_days: int, weekday: int, hour: int,
                    minute: int, email_me: bool) -> ReportSchedule:
    _validate(db, user, "analytics", workspace_id, utcnow().date(), utcnow().date(), fmt)
    if not 1 <= range_days <= MAX_RANGE_DAYS or not 0 <= weekday <= 6 or not 0 <= hour <= 23 or not 0 <= minute <= 59:
        raise HTTPException(status_code=422, detail="That schedule is not valid.")
    existing = db.query(ReportSchedule).filter(ReportSchedule.user_id == user.id).count()
    if existing >= 10:
        raise HTTPException(status_code=409, detail="You can keep up to 10 schedules.")
    s = ReportSchedule(tenant_id=user.tenant_id, user_id=user.id, workspace_id=workspace_id, format=fmt,
                       range_days=range_days, weekday=weekday, hour=hour, minute=minute, email_me=email_me)
    db.add(s)
    db.commit()
    db.refresh(s)
    return s


def list_schedules(db: Session, user: User) -> list[dict]:
    _check_role(user)
    rows = db.query(ReportSchedule).filter(ReportSchedule.user_id == user.id).order_by(ReportSchedule.created_at).all()
    return [schedule_to_response(s) for s in rows]


def delete_schedule(db: Session, user: User, schedule_id) -> None:
    s = db.query(ReportSchedule).filter(ReportSchedule.id == schedule_id, ReportSchedule.user_id == user.id).first()
    if s is None:
        raise HTTPException(status_code=404, detail="Schedule not found.")
    db.delete(s)
    db.commit()


# --------------------------------------------------------------------------- jobs
def purge_expired_files() -> int:
    """Housekeeping: delete the stored file once its 7 days are up. The row stays as history ("Expired")."""
    from sqlalchemy import text

    from app.database.connection import SessionLocal
    from app.services import minio_service

    s = SessionLocal()
    s.info["user_role"] = "SYSTEM"
    purged = 0
    try:
        rows = s.execute(text("SELECT id, file_key FROM public.reports WHERE file_key IS NOT NULL AND expires_at <= :now"),
                         {"now": utcnow()}).all()
        for report_id, key in rows:
            try:
                minio_service.delete_report_file(key)
            except Exception:
                logger.warning("could not delete report file %s; will retry next run", key)
                continue
            s.execute(text("UPDATE public.reports SET file_key = NULL, updated_at = now() WHERE id = :id"), {"id": report_id})
            purged += 1
        s.commit()
        return purged
    finally:
        s.close()


def run_due_schedules(now: datetime | None = None) -> int:
    """FR-RP6: turn every schedule that is due into an ordinary report request. Returns how many were queued."""
    from sqlalchemy import or_

    from app.database.connection import SessionLocal

    now = now or utcnow()
    today = now.date()
    s = SessionLocal()
    s.info["user_role"] = "SYSTEM"
    queued: list[Report] = []
    try:
        due = (
            s.query(ReportSchedule)
            .filter(ReportSchedule.weekday == now.weekday(),
                    or_(ReportSchedule.hour < now.hour,
                        (ReportSchedule.hour == now.hour) & (ReportSchedule.minute <= now.minute)),
                    or_(ReportSchedule.last_run_on.is_(None), ReportSchedule.last_run_on < today))
            .with_for_update(skip_locked=True).all()
        )
        for sched in due:
            owner = s.query(User).filter(User.id == sched.user_id).first()
            sched.last_run_on = today                      # even for a disabled owner: do not look at it again today
            if owner is None or owner.status != "ACTIVE":
                continue
            end = today - timedelta(days=1)
            report = Report(tenant_id=sched.tenant_id, requested_by=sched.user_id, workspace_id=sched.workspace_id,
                            kind="analytics", range_start=end - timedelta(days=sched.range_days - 1), range_end=end,
                            format=sched.format, email_me=sched.email_me, schedule_id=sched.id)
            s.add(report)
            queued.append(report)
        s.commit()
        for report in queued:
            publish_request(s, report)                     # the worker cannot tell it from a person's request
        return len(queued)
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()
