"""
The report worker. Consumes ``reports.build`` one message at a time (prefetch 1).

    queued -> running (progress 10 .. 95 %) -> ready            file stored in MinIO, valid for 7 days
    a build fails -> status goes back to queued with the reason, the message waits in a retry queue
        attempt 1 fails -> reports.build.retry.30s -> back into reports.build
        attempt 2 fails -> reports.build.retry.2m
        attempt 3 fails -> reports.build.retry.10m
        attempt 4 fails -> reports.build.dlq, status failed, the screen shows "Try again"

The numbers are queried with a session that carries the REQUESTER's identity, so row-level security decides what
the report may contain. Progress and status are written by a separate system session so they are
visible to the screen while the build is still running.

Run:  celery -A app.messaging.celery_app worker -P solo -Q reports.build -l INFO
"""
import logging
from datetime import timedelta

from sqlalchemy import text

from app.core.config import settings
from app.database.connection import SessionLocal
from app.messaging.celery_app import celery_app
from app.messaging.envelope import is_valid_envelope
from app.messaging.events import record_event
from app.messaging.publisher import REPORT_TASK, publish_to_dlq, publish_to_queue
from app.messaging.topology import REPORT_RETRY_QUEUES, REPORTS_QUEUE
from app.models.report import Report
from app.services import minio_service, report_builder
from app.services.report_service import utcnow

logger = logging.getLogger("SNIP.reportworker")

READY, RETRYING, FAILED, DUPLICATE = "ready", "retrying", "failed", "duplicate"


class PermanentReportError(Exception):
    """Retrying cannot help (the requester no longer exists or is disabled)."""


def _session(tenant_id, user_id=None, role="SYSTEM"):
    s = SessionLocal()
    s.info["tenant_id"] = str(tenant_id)
    s.info["user_role"] = role
    if user_id:
        s.info["user_id"] = str(user_id)
    return s


def _update(report_id, tenant_id, **fields) -> None:
    """Write status/progress in its own short transaction so the screen sees it immediately."""
    s = _session(tenant_id)
    try:
        sets = ", ".join(f"{k} = :{k}" for k in fields)
        s.execute(text(f"UPDATE public.reports SET {sets}, updated_at = now() WHERE id = :id"),
                  {**fields, "id": report_id})
        s.commit()
    finally:
        s.close()


def _build(report: Report, requester: dict) -> None:
    rid, tenant = report.id, report.tenant_id
    _update(rid, tenant, progress=10)
    user_db = _session(tenant, requester["id"], requester["role"])         # row-level security = the requester
    try:
        if report.kind == "links_export":
            data = report_builder.collect_links_export(user_db, report)
        else:
            data = report_builder.collect(user_db, report, progress=lambda pct: _update(rid, tenant, progress=pct))
    finally:
        user_db.close()
    _update(rid, tenant, progress=70)

    now = utcnow()
    if report.format == "pdf":
        content, ctype, ext = report_builder.render_pdf(data, requester["full_name"], now), "application/pdf", "pdf"
    else:
        content, ctype, ext = report_builder.render_csv(data), "text/csv", "csv"
    _update(rid, tenant, progress=85)

    stem = "snip-links" if report.kind == "links_export" else "snip-report"
    name = (f"{stem}-{now:%Y-%m-%d}.{ext}" if report.kind == "links_export"
            else f"{stem}-{report.range_start}-to-{report.range_end}.{ext}")
    key = f"{tenant}/{rid}.{ext}"
    minio_service.upload_report_file(key, content, ctype)
    _update(rid, tenant, progress=95)

    expires = now + timedelta(days=settings.REPORT_LINK_VALID_DAYS)
    s = _session(tenant)
    try:
        s.execute(text(
            "UPDATE public.reports SET status = 'ready', progress = 100, file_key = :k, file_name = :n, "
            "file_size = :z, expires_at = :e, error = NULL, finished_at = now(), updated_at = now() WHERE id = :id"),
            {"k": key, "n": name, "z": len(content), "e": expires, "id": rid})
        # report.ready goes out with the status change (FR-RP3): the notification worker tells the person
        record_event(s, "report.ready", tenant, {
            "report_id": str(rid), "user_id": str(requester["id"]), "email": requester["email"],
            "file_name": name, "format": report.format, "email_me": bool(report.email_me),
            "expires_at": expires.isoformat(),
        })
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def _load(report_id):
    s = SessionLocal()
    s.info["user_role"] = "SYSTEM"
    s.info["tenant_id"] = ""
    try:
        row = s.execute(text("SELECT tenant_id FROM public.reports WHERE id = :id"), {"id": report_id}).first()
        if row is None:
            return None, None
        s.info["tenant_id"] = str(row[0])
        s.rollback()                                            # next statement starts with the tenant set
        report = s.query(Report).filter(Report.id == report_id).first()
        if report is not None:
            s.expunge(report)
        return report, str(row[0])
    finally:
        s.close()


def _requester(report: Report) -> dict:
    s = _session(report.tenant_id)
    try:
        row = s.execute(text("SELECT id, full_name, email, role, status FROM public.users WHERE id = :u"),
                        {"u": report.requested_by}).mappings().first()
    finally:
        s.close()
    if row is None or row["status"] != "ACTIVE":
        raise PermanentReportError("The person who asked for this report no longer has access.")
    return dict(row)


def handle_report(envelope: dict) -> str:
    if not is_valid_envelope(envelope) or "report_id" not in envelope.get("payload", {}):
        logger.error("report message without a valid envelope parked in the DLQ")
        publish_to_dlq(REPORT_TASK, REPORTS_QUEUE, {"event_id": "invalid", "type": "report.invalid", "company_id": None,
                                                     "occurred_at": "", "payload": {"raw": str(envelope)[:500]}},
                       "not a valid report envelope")
        return FAILED

    report, tenant = _load(envelope["payload"]["report_id"])
    if report is None:
        logger.warning("report %s no longer exists; message dropped", envelope["payload"]["report_id"])
        return DUPLICATE
    if report.status in ("ready", "failed"):                    # a duplicate delivery of a finished request
        return DUPLICATE

    attempt = report.attempt + 1
    _update(report.id, tenant, status="running", attempt=attempt, progress=0, error=None)
    try:
        _build(report, _requester(report))
        return READY
    except Exception as exc:
        reason = f"{type(exc).__name__}: {exc}"[:500]
        permanent = isinstance(exc, PermanentReportError)
        if not permanent and attempt < settings.REPORT_MAX_ATTEMPTS:
            queue, ttl_ms = REPORT_RETRY_QUEUES[min(attempt, len(REPORT_RETRY_QUEUES)) - 1]
            scale = settings.REPORT_RETRY_DELAY_SCALE
            _update(report.id, tenant, status="queued", progress=0,
                    error=f"Attempt {attempt} failed, trying again shortly. {reason}")
            publish_to_queue(REPORT_TASK, queue, envelope, expiration=(ttl_ms / 1000 * scale) if scale != 1 else None)
            logger.warning("report %s attempt %s failed (%s); retry in %s ms", report.id, attempt, reason, ttl_ms)
            return RETRYING
        _update(report.id, tenant, status="failed", progress=0, error=reason, finished_at=utcnow())
        publish_to_dlq(REPORT_TASK, REPORTS_QUEUE, envelope, reason)
        logger.error("report %s failed for good after %s attempt(s): %s", report.id, attempt, reason)
        return FAILED


@celery_app.task(name=REPORT_TASK, acks_late=True, acks_on_failure_or_timeout=False, ignore_result=True)
def build_report_task(envelope):
    return handle_report(envelope)
