"""
Link activity (Roles screens C4 / M3). Append-only; written in the SAME
transaction as the change it describes, so a change and its history never
disagree. Read access follows ``can_manage_link`` (owner or workspace
Coordinator), enforced by row-level security and again by the API.
"""
import json

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models.user import User


def record(db: Session, actor: User, link_id, action: str, details: dict | None = None) -> None:
    """Insert one activity row. No RETURNING: it only has to pass the INSERT policy."""
    db.execute(
        text(
            "INSERT INTO public.link_activity (tenant_id, link_id, actor_id, actor_name, action, details) "
            "VALUES (:tenant, :link, :actor, :name, :action, CAST(:details AS jsonb))"
        ),
        {
            "tenant": actor.tenant_id,
            "link": link_id,
            "actor": actor.id,
            "name": actor.full_name,
            "action": action,
            "details": json.dumps(details or {}, default=str),
        },
    )


def list_for_link(db: Session, link_id, limit: int = 100) -> list[dict]:
    rows = db.execute(
        text(
            "SELECT id, actor_name, action, details, created_at FROM public.link_activity "
            "WHERE link_id = :link ORDER BY created_at DESC, id DESC LIMIT :limit"
        ),
        {"link": link_id, "limit": limit},
    ).mappings().all()
    return [dict(r) for r in rows]
