"""
The three listeners of the ``snip.events`` topic exchange . Each has its own queue:

    notify.inapp    -> notification listener: in-app notification (+ email) per the person's preferences
    audit.write     -> audit listener: one audit_logs row for the events that have no audit row yet
    sessions.revoke -> session revoker: signs a disabled user out everywhere

Adding a listener later means a new queue + binding in ``topology.py`` and a function here; nothing that publishes
an event changes.

A worker handles the roles of the queues it consumes. Several roles in one worker are fine (the usual dev set-up):
every role is idempotent per (consumer, event_id), so a message copy that arrives from another role's queue is
acknowledged without doing the work twice.

    celery -A app.messaging.celery_app worker -P solo -Q notify.inapp,audit.write,sessions.revoke -l INFO
"""
import json
import logging
from datetime import datetime

from sqlalchemy import text

from app.core.config import settings
from app.messaging.celery_app import celery_app
from app.messaging.decorators import run_idempotent
from app.messaging.envelope import is_valid_envelope
from app.messaging.publisher import EVENT_TASK, publish_to_dlq
from app.messaging.topology import AUDIT_QUEUE, NOTIFY_QUEUE, SESSIONS_QUEUE
from app.services import notification_service as notifications
from app.services.email_service import send_link_shared_email, send_link_spike_email, send_report_ready_email

logger = logging.getLogger("SNIP.events")


# notification listener
def notify_listener(db, envelope: dict) -> None:
    kind, p = envelope["type"], envelope["payload"]

    if kind == "link.shared":
        who = p["shared_by_name"]
        stored = notifications.deliver(
            db, envelope, p["shared_with_user_id"], kind,
            title=f"{who} shared a link with you",
            body=p.get("title") or f"snip.to/{p['short_code']}",
            link="/shared",
        )
        if notifications.wants_email(db, p["shared_with_user_id"], kind):
            # deterministic id: if this handler is ever re-run the email worker drops the duplicate
            send_link_shared_email(
                p["shared_with_email"],
                {"shared_by_name": who, "title": p.get("title"), "short_code": p["short_code"],
                 "ends_at": p.get("ends_at"), "open_url": p["open_url"]},
                company_id=envelope["company_id"],
                event_id=f"{envelope['event_id']}-mail-{p['shared_with_user_id']}",
            )
        return

    if kind == "share.expiring":                       # in-app to the Viewer and to the person who shared (PRD section 16)
        label = p.get("title") or f"snip.to/{p['short_code']}"
        ends = datetime.fromisoformat(p["ends_at"])
        when = f"{ends:%d %b %Y, %H:%M} UTC" if ends.tzinfo else f"{ends:%d %b %Y, %H:%M}"
        notifications.deliver(db, envelope, p["viewer_id"], kind, title=f"Your access to {label} ends tomorrow",
                              body=f"Shared by {p['sharer_name']}. Access ends {when}.", link="/shared")
        if p["sharer_id"] != p["viewer_id"]:
            notifications.deliver(db, envelope, p["sharer_id"], kind,
                                  title=f"{p['viewer_name']}'s access to {label} ends tomorrow",
                                  body=f"The share ends {when}. Share it again if they still need it.",
                                  link=f"/links/{p['link_id']}")
        return

    if kind == "link.spike":
        info = db.execute(
            text("SELECT owner_id, tenant_id, short_code, title FROM public.link_alert_info(CAST(:l AS uuid))"),
            {"l": p["link_id"]},
        ).mappings().first()
        if info is None:
            return
        people = db.execute(
            text("SELECT id, email FROM public.users WHERE status = 'ACTIVE' AND tenant_id = :t "
                 "AND (role = 'COORDINATOR' OR id = :o)"),
            {"t": info["tenant_id"], "o": info["owner_id"]},
        ).all()
        code = info["short_code"]
        if p["reason"] == "limit":
            title = f"snip.to/{code} hit the {p['per_minute']:,} clicks per minute limit"
            body = "Some visitors were shown 'Too many requests'. Check where the traffic comes from."
        else:
            title = f"snip.to/{code} is getting {p['times_normal']}x its normal traffic"
            body = f"{p['per_minute']:,} clicks in the last minute (normally about {p['normal_per_minute']})."
        for user_id, email in people:
            notifications.deliver(db, envelope, user_id, kind, title=title, body=body, link=f"/links/{p['link_id']}")
            if notifications.wants_email(db, user_id, kind):
                send_link_spike_email(
                    email,
                    {"short_code": code, "reason": p["reason"], "per_minute": p["per_minute"],
                     "normal_per_minute": p["normal_per_minute"], "times_normal": p["times_normal"],
                     "open_url": f"{settings.FRONTEND_URL.rstrip('/')}/links/{p['link_id']}"},
                    company_id=envelope["company_id"], event_id=f"{envelope['event_id']}-mail-{user_id}",
                )
        return

    if kind == "system.alert":
        for user_id in p.get("notify_user_ids", []):
            notifications.deliver(db, envelope, user_id, kind, title=f"System warning: {p['queue']}",
                                  body=p["message"], link="/admin/system-health")
        return

    if kind == "report.ready":
        notifications.deliver(
            db, envelope, p["user_id"], kind,
            title="Your report is ready",
            body=f"{p['file_name']} - ready to download for the next {settings.REPORT_LINK_VALID_DAYS} days.",
            link="/reports",
        )
        if p.get("email_me") and notifications.wants_email(db, p["user_id"], kind):
            expires = datetime.fromisoformat(p["expires_at"])
            send_report_ready_email(
                p["email"],
                {"file_name": p["file_name"], "valid_days": settings.REPORT_LINK_VALID_DAYS,
                 "expires_on": f"{expires:%d %b %Y}", "open_url": f"{settings.FRONTEND_URL.rstrip('/')}/reports"},
                company_id=envelope["company_id"],
                event_id=f"{envelope['event_id']}-mail-{p['user_id']}",
            )
        return

    if kind in ("link.updated", "link.deleted"):
        if p["actor_id"] == p["owner_id"]:                       # you changed your own link: no notice
            return
        verb = "changed" if kind == "link.updated" else "moved to Trash"
        what = f" ({', '.join(p['changes'])})" if p.get("changes") else ""
        notifications.deliver(
            db, envelope, p["owner_id"], kind,
            title=f"{p['actor_name']} {verb} your link snip.to/{p['short_code']}",
            body=("Changed" + what) if kind == "link.updated" else "It stops redirecting now and can be restored for 30 days.",
            link=f"/links/{p['link_id']}",
        )
        return

    if kind == "user.disabled":
        for user_id in p.get("notify_user_ids", []):
            notifications.deliver(
                db, envelope, user_id, kind,
                title=f"{p['name']} was disabled",
                body=f"{p['by_name']} disabled this account. Their sessions were ended.",
                link="/people",
            )


#  audit listener
_AUDIT_ACTIONS = {
    "link.shared": "LINK_SHARED",
    "link.updated": "LINK_UPDATED",
    "link.deleted": "LINK_DELETED",
    "password.reset_requested": "PASSWORD_RESET_REQUESTED",
}
# user.invited and user.disabled already write their audit row in the request that caused them
# (USER_INVITED, USER_DISABLED), so listening to them here would record each twice.


def audit_listener(db, envelope: dict) -> None:
    action = _AUDIT_ACTIONS.get(envelope["type"])
    if action is None:
        return
    p = envelope["payload"]
    if envelope["type"] == "link.shared":
        actor, target = p.get("shared_by_id"), p.get("shared_with_user_id")
        details = {"link_id": p["link_id"], "short_code": p["short_code"], "ends_at": p.get("ends_at")}
    elif envelope["type"] == "password.reset_requested":
        actor, target = None, p.get("user_id")
        details = {"via": p.get("via")}
    else:
        actor, target = p.get("actor_id"), None
        details = {"link_id": p["link_id"], "short_code": p["short_code"], "changes": p.get("changes")}
    db.execute(
        text("INSERT INTO public.audit_logs (id, tenant_id, actor_user_id, target_user_id, action, details) "
             "VALUES (gen_random_uuid(), CAST(:t AS uuid), :a, :g, :act, CAST(:d AS jsonb))"),
        {"t": envelope["company_id"], "a": actor, "g": target, "act": action, "d": json.dumps(details)},
    )


#  session revoker
def session_listener(db, envelope: dict) -> None:
    if envelope["type"] != "user.disabled":
        return
    db.execute(
        text("UPDATE public.user_sessions SET revoked_at = now() WHERE user_id = :u AND revoked_at IS NULL"),
        {"u": envelope["payload"]["user_id"]},
    )


LISTENERS = {
    NOTIFY_QUEUE: ("notify", notify_listener),
    AUDIT_QUEUE: ("audit", audit_listener),
    SESSIONS_QUEUE: ("session_revoker", session_listener),
}


def handle_event(envelope: dict, queues: list[str] | None = None) -> dict:
    """Run the listeners of the given queues (default: all) once each; returns {consumer: result}."""
    if not is_valid_envelope(envelope):
        logger.error("event without a valid envelope parked in the DLQ")
        publish_to_dlq(EVENT_TASK, AUDIT_QUEUE, {"event_id": "invalid", "type": "event.invalid", "company_id": None,
                                                  "occurred_at": "", "payload": {"raw": str(envelope)[:500]}},
                       "not a valid envelope")
        return {}
    results = {}
    for queue in (queues or list(LISTENERS)):
        consumer, listener = LISTENERS[queue]
        results[consumer] = run_idempotent(consumer, envelope, listener)
    return results


def _consumed_queues() -> list[str]:
    """The listener queues this worker process consumes (set by ``-Q``); all of them if it cannot tell."""
    try:
        names = set(celery_app.amqp.queues.consume_from)
    except Exception:
        names = set()
    mine = [q for q in LISTENERS if q in names]
    return mine or list(LISTENERS)


@celery_app.task(name=EVENT_TASK, acks_late=True, acks_on_failure_or_timeout=False, ignore_result=True)
def on_event(envelope):
    return handle_event(envelope, _consumed_queues())
