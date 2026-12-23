"""
In-app notifications and per-user preferences (FR-N1, FR-N2).

The notification WORKER writes rows through ``deliver``; the API reads them for the signed-in person only (row-level
security enforces "only mine"). Sign-in codes and password resets are not in this table of choices: they are always
sent and cannot be switched off (FR-N2).
"""
from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy import func, text
from sqlalchemy.orm import Session

from app.models.notification import Notification, NotificationPref
from app.models.user import User


@dataclass(frozen=True)
class EventType:
    key: str
    label: str
    description: str
    in_app: bool = True
    email: bool = True


# The events a person may choose channels for. Defaults: in-app always on, email on for things that need attention.
EVENT_TYPES: dict[str, EventType] = {e.key: e for e in [
    EventType("link.shared", "A link is shared with me", "A Coordinator or Member shares a link with you.", True, True),
    EventType("share.expiring", "A share is about to end", "A share you gave or received ends within a day.", True, False),
    EventType("report.ready", "A report is ready", "A report you asked for has finished.", True, True),
    EventType("link.spike", "A link gets a sudden spike", "One of your links gets far more clicks than usual.", True, True),
    EventType("link.updated", "Someone edits my link", "Another person changes the destination, title or tags of your link.", True, False),
    EventType("link.deleted", "Someone deletes my link", "Another person moves your link to Trash.", True, False),
    EventType("user.disabled", "A person is disabled", "An Admin disables someone in your company (Coordinators).", True, False),
    EventType("system.alert", "A system warning", "A queue has dead letters or is not keeping up (Admins).", True, False),
]}

ALWAYS_ON = [
    {"key": "auth.codes", "label": "Sign-in and verification codes",
     "description": "Always sent by email. They cannot be turned off."},
    {"key": "auth.password_reset", "label": "Password reset links and codes",
     "description": "Always sent by email. They cannot be turned off."},
]


def effective_prefs(db: Session, user_id, event_type: str) -> tuple[bool, bool]:
    """(in_app, email) for one person and event type: their saved choice, else the default."""
    default = EVENT_TYPES[event_type]
    row = db.query(NotificationPref).filter(
        NotificationPref.user_id == user_id, NotificationPref.event_type == event_type
    ).first()
    return (row.in_app, row.email) if row else (default.in_app, default.email)


def deliver(db: Session, envelope: dict, user_id, event_type: str, title: str, body: str | None,
            link: str | None) -> bool:
    """Worker side: store one in-app notification unless this person turned it off. Returns True if stored."""
    in_app, _ = effective_prefs(db, user_id, event_type)
    if not in_app:
        return False
    result = db.execute(
        text("INSERT INTO public.notifications (tenant_id, user_id, event_id, type, title, body, link) "
             "VALUES (CAST(:t AS uuid), :u, :e, :ty, :ti, :b, :l) ON CONFLICT (event_id, user_id) DO NOTHING"),
        {"t": envelope["company_id"], "u": user_id, "e": envelope["event_id"], "ty": event_type,
         "ti": title[:300], "b": body, "l": link},
    )
    return result.rowcount == 1


def wants_email(db: Session, user_id, event_type: str) -> bool:
    return effective_prefs(db, user_id, event_type)[1]


# ------------------------------- API side ------------------------------------
def to_response(n: Notification) -> dict:
    return {"id": n.id, "type": n.type, "title": n.title, "body": n.body, "link": n.link,
            "read": n.read_at is not None, "read_at": n.read_at, "created_at": n.created_at}


def list_notifications(db: Session, user: User, unread_only: bool, limit: int, offset: int) -> dict:
    q = db.query(Notification).filter(Notification.user_id == user.id)
    unread = q.filter(Notification.read_at.is_(None)).count()
    if unread_only:
        q = q.filter(Notification.read_at.is_(None))
    total = q.count()
    rows = q.order_by(Notification.created_at.desc(), Notification.id.desc()).offset(offset).limit(limit).all()
    return {"total": total, "unread": unread, "limit": limit, "offset": offset,
            "items": [to_response(n) for n in rows]}


def unread_count(db: Session, user: User) -> int:
    return db.query(Notification).filter(Notification.user_id == user.id, Notification.read_at.is_(None)).count()


def mark_read(db: Session, user: User, notification_id: int) -> dict:
    n = db.query(Notification).filter(Notification.id == notification_id, Notification.user_id == user.id).first()
    if n is None:
        raise HTTPException(status_code=404, detail="Notification not found")
    if n.read_at is None:
        n.read_at = func.now()
        db.commit()
        db.refresh(n)
    return to_response(n)


def mark_all_read(db: Session, user: User) -> int:
    updated = db.execute(
        text("UPDATE public.notifications SET read_at = now() WHERE user_id = :u AND read_at IS NULL"),
        {"u": user.id},
    ).rowcount
    db.commit()
    return updated


def get_preferences(db: Session, user: User) -> dict:
    saved = {p.event_type: p for p in db.query(NotificationPref).filter(NotificationPref.user_id == user.id).all()}
    items = []
    for e in EVENT_TYPES.values():
        p = saved.get(e.key)
        items.append({"event_type": e.key, "label": e.label, "description": e.description,
                      "in_app": p.in_app if p else e.in_app, "email": p.email if p else e.email})
    return {"items": items, "always_on": ALWAYS_ON}


def set_preference(db: Session, user: User, event_type: str, in_app: bool, email: bool) -> dict:
    if event_type not in EVENT_TYPES:
        # sign-in codes and password resets are always on: asking to change them is refused, not ignored
        raise HTTPException(status_code=422, detail="This notification cannot be changed.")
    pref = db.query(NotificationPref).filter(
        NotificationPref.user_id == user.id, NotificationPref.event_type == event_type).first()
    if pref is None:
        db.add(NotificationPref(user_id=user.id, event_type=event_type, in_app=in_app, email=email))
    else:
        pref.in_app, pref.email = in_app, email
        pref.updated_at = func.now()
    db.commit()
    return get_preferences(db, user)
