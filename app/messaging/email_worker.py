"""
The email worker . Consumes ``email.send`` one message at a time (prefetch 1), so
the broker's priority ordering decides what goes out next (OTP before digests, FR-N3, AC21).

    attempt 1 fails (temporary) -> email.send.retry.10s  -> back into email.send
    attempt 2 fails             -> email.send.retry.1m
    attempt 3 fails             -> email.send.retry.10m
    attempt 4 fails             -> email.dlq, log status "failed"
    permanent failure (5xx)     -> email.dlq straight away, no retries

Idempotency : the SMTP send and the "processed" marker commit together and only on success.
A failed attempt rolls the marker back, so the retry (same event_id) is allowed to try again, while a
duplicate of an email that WAS sent is acknowledged without sending a second one.

Run:  celery -A app.messaging.celery_app worker -P solo -Q email.send -l INFO
"""
import json
import logging
import smtplib
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from app.core.config import settings
from app.database.connection import SessionLocal
from app.messaging.celery_app import celery_app
from app.messaging.decorators import DUPLICATE, run_idempotent
from app.messaging.envelope import is_valid_envelope
from app.messaging.publisher import EMAIL_TASK, publish_to_dlq, publish_to_queue
from app.messaging.topology import EMAIL_QUEUE, EMAIL_RETRY_QUEUES
from app.services.email_service import is_retryable, render_email, smtp_deliver

logger = logging.getLogger("SNIP.emailworker")

SENT, RETRYING, FAILED = "sent", "retrying", "failed"
PERMANENT, TEMPORARY = "permanent", "temporary"


def classify(exc: Exception) -> tuple[str, str]:
    """('permanent' | 'temporary', last SMTP response). 5xx is permanent; 4xx, timeouts, refused connections are not."""
    code = None
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        codes = [v[0] for v in exc.recipients.values()]
        code = max(codes) if codes else None
        detail = "; ".join(f"{k}: {v[0]} {v[1].decode(errors='ignore') if isinstance(v[1], bytes) else v[1]}"
                           for k, v in exc.recipients.items())
    elif isinstance(exc, smtplib.SMTPResponseException):
        code = exc.smtp_code
        err = exc.smtp_error
        detail = err.decode(errors="ignore") if isinstance(err, bytes) else str(err)
    else:
        detail = f"{type(exc).__name__}: {exc}"

    response = f"{code} {detail}".strip() if code else detail
    if isinstance(exc, ValueError):                      # bad template / bad context: retrying cannot help
        return PERMANENT, response
    if code is not None:
        return (PERMANENT if code >= 500 else TEMPORARY), response
    return TEMPORARY, response                           # timeout, connection refused, server disconnected


def _system_session(company_id):
    session = SessionLocal()
    session.info["tenant_id"] = company_id
    session.info["user_role"] = "SYSTEM"
    return session


_UPSERT = text("""
    INSERT INTO public.email_log (event_id, tenant_id, recipient, template, priority, attempt, status, payload)
    VALUES (:event_id, CAST(:tenant AS uuid), :recipient, :template, :priority, 1, :status, CAST(:payload AS jsonb))
    ON CONFLICT (event_id) DO UPDATE SET attempt = public.email_log.attempt + 1, updated_at = now()
    RETURNING attempt
""")


def _keep_payload(envelope: dict):
    p = envelope["payload"]
    if not is_retryable(p["template"], p.get("context", {})):
        return None
    return json.dumps(envelope, default=str)


def _args(envelope: dict, status: str) -> dict:
    p = envelope["payload"]
    return {"event_id": envelope["event_id"], "tenant": envelope.get("company_id"), "recipient": p["to"],
            "template": p["template"], "priority": p.get("priority", 5), "status": status,
            "payload": _keep_payload(envelope)}


def _send_and_log(session, envelope: dict) -> None:
    """The unit of work: render, send, record success. Any exception rolls the whole thing back."""
    p = envelope["payload"]
    subject, body = render_email(p["template"], p["to"], p.get("context", {}))
    smtp_deliver(p["to"], subject, body)
    session.execute(_UPSERT, _args(envelope, SENT))
    session.execute(
        text("UPDATE public.email_log SET status = 'sent', sent_at = now(), next_try_at = NULL, "
             "last_response = '250 OK', payload = NULL, updated_at = now() WHERE event_id = :e"),
        {"e": envelope["event_id"]},
    )


def _record_failure(envelope: dict, kind: str, response: str) -> tuple[int, bool]:
    """Count the attempt and decide: returns (attempt, will_retry)."""
    session = _system_session(envelope.get("company_id"))
    try:
        attempt = session.execute(_UPSERT, _args(envelope, RETRYING)).scalar()
        will_retry = kind == TEMPORARY and attempt < settings.EMAIL_MAX_ATTEMPTS
        if will_retry:
            delay_ms = EMAIL_RETRY_QUEUES[min(attempt, len(EMAIL_RETRY_QUEUES)) - 1][1]
            next_try = datetime.now(timezone.utc) + timedelta(milliseconds=delay_ms * settings.EMAIL_RETRY_DELAY_SCALE)
        else:
            next_try = None
        session.execute(
            text("UPDATE public.email_log SET status = :s, last_response = :r, next_try_at = :n, updated_at = now() "
                 "WHERE event_id = :e"),
            {"s": RETRYING if will_retry else FAILED, "r": response[:1000], "n": next_try, "e": envelope["event_id"]},
        )
        session.commit()
        return attempt, will_retry
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def handle_email(envelope: dict) -> str:
    if not is_valid_envelope(envelope) or "to" not in envelope.get("payload", {}):
        logger.error("email message without a valid envelope parked in the DLQ")
        publish_to_dlq(EMAIL_TASK, EMAIL_QUEUE, {"event_id": "invalid", "type": "email.invalid", "company_id": None,
                                                  "occurred_at": "", "payload": {"raw": str(envelope)[:500]}},
                       "not a valid email envelope")
        return FAILED

    try:
        result = run_idempotent("email", envelope, _send_and_log)
        return "duplicate" if result == DUPLICATE else SENT
    except Exception as exc:
        kind, response = classify(exc)
        attempt, will_retry = _record_failure(envelope, kind, response)
        priority = envelope["payload"].get("priority", 5)          # FR-EM6: priority 9 survives every retry
        if will_retry:
            queue, ttl_ms = EMAIL_RETRY_QUEUES[min(attempt, len(EMAIL_RETRY_QUEUES)) - 1]
            scale = settings.EMAIL_RETRY_DELAY_SCALE
            publish_to_queue(EMAIL_TASK, queue, envelope, priority=priority,
                             expiration=(ttl_ms / 1000 * scale) if scale != 1 else None)
            logger.warning("email %s attempt %s failed (%s); retry in %s ms", envelope["event_id"], attempt, response, ttl_ms)
            return RETRYING
        publish_to_dlq(EMAIL_TASK, EMAIL_QUEUE, envelope, response)
        logger.error("email %s failed for good after %s attempt(s): %s", envelope["event_id"], attempt, response)
        return FAILED


@celery_app.task(name=EMAIL_TASK, acks_late=True, acks_on_failure_or_timeout=False, ignore_result=True)
def send_email_task(envelope):
    return handle_email(envelope)
