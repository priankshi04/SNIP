"""
Coordinator link tools (Roles screens C3 / C4): change owner, reassign links
whose owner is disabled, bulk actions, tags across a workspace, and the
activity list. Every step goes through the same service functions and
row-level-security rules as a single edit, so a bulk action can never do what
one click could not.
"""
from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models.link import Link
from app.models.user import User
from app.models.workspace import Workspace
from app.models.workspace_member import WorkspaceMember
from app.services import link_activity
from app.services.link_service import (
    authorise_link_management,
    check_workspace_view_access,
    clean_tags,
    delete_link,
    get_link_by_id,
    update_link,
    _load_link_for_change,
    MAX_TAGS,
)


def _require_coordinator(user: User) -> None:
    if user.role != "COORDINATOR":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only Coordinators can do this.")


def _workspace_of_managed_link(db: Session, user: User, workspace_id) -> Workspace:
    _require_coordinator(user)
    ws = db.query(Workspace).filter(Workspace.id == workspace_id, Workspace.tenant_id == user.tenant_id).first()
    if not ws or ws.created_by != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can manage only your own workspaces.")
    return ws


# --------------------------------------------------------------------------- #
# change owner
# --------------------------------------------------------------------------- #
def owner_candidates(db: Session, user: User, workspace_id) -> list[dict]:
    """Active Members and Coordinators of the workspace who can own a link."""
    ws = _workspace_of_managed_link(db, user, workspace_id)
    rows = (
        db.query(User)
        .outerjoin(WorkspaceMember, (WorkspaceMember.user_id == User.id)
                   & (WorkspaceMember.workspace_id == ws.id))
        .filter(
            User.tenant_id == user.tenant_id,
            User.status == "ACTIVE",
            User.role.in_(("MEMBER", "COORDINATOR")),
            (WorkspaceMember.user_id.isnot(None)) | (User.id == ws.created_by),
        )
        .order_by(User.full_name.asc())
        .all()
    )
    return [{"user_id": u.id, "full_name": u.full_name, "email": u.email, "role": u.role} for u in rows]


def change_owner(db: Session, user: User, link_id, new_owner_id) -> Link:
    _require_coordinator(user)
    link = _load_link_for_change(db, user, link_id, deleted=False)
    authorise_link_management(db, user, link)

    if link.created_by == new_owner_id:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="That person already owns this link.")

    allowed = {c["user_id"]: c for c in owner_candidates(db, user, link.workspace_id)}
    target = allowed.get(new_owner_id)
    if not target:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The new owner must be an active Member or Coordinator of this workspace.",
        )

    old_owner = db.query(User).filter(User.id == link.created_by).first()
    db.refresh(link, with_for_update=True)
    link.created_by = new_owner_id
    link_activity.record(db, user, link.id, "owner_changed",
                         {"from": old_owner.full_name if old_owner else None, "to": target["full_name"]})
    db.commit()
    db.refresh(link)
    return link


# --------------------------------------------------------------------------- #
# bulk
# --------------------------------------------------------------------------- #
def bulk_action(db: Session, user: User, action: str, link_ids, tag=None, owner_id=None) -> dict:
    _require_coordinator(user)
    cleaned_tag = None
    if action == "add_tag":
        tags = clean_tags([tag] if tag else [])
        if not tags:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Enter a valid tag.")
        cleaned_tag = tags[0]
    if action == "change_owner" and not owner_id:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Choose the new owner.")

    done, skipped = 0, []
    for link_id in dict.fromkeys(link_ids):
        try:
            if action == "trash":
                delete_link(db, user, link_id)
            elif action == "add_tag":
                link = get_link_by_id(db, user, link_id)
                current = list(link.tags or [])
                if cleaned_tag in current:
                    done += 1
                    continue
                if len(current) >= MAX_TAGS:
                    raise HTTPException(status_code=422, detail=f"A link can have at most {MAX_TAGS} tags.")
                update_link(db, user, link_id, tags=current + [cleaned_tag], fields={"tags"})
            else:
                change_owner(db, user, link_id, owner_id)
            done += 1
        except HTTPException as exc:
            db.rollback()
            skipped.append({"link_id": link_id, "reason": str(exc.detail)})
    return {"action": action, "done": done, "skipped": skipped}


# --------------------------------------------------------------------------- #
# tags
# --------------------------------------------------------------------------- #
def list_tags(db: Session, user: User, workspace_id) -> list[dict]:
    check_workspace_view_access(db, user, workspace_id)
    rows = db.execute(
        text(
            "SELECT t AS tag, count(*) AS count FROM public.links l, unnest(l.tags) AS t "
            "WHERE l.workspace_id = :ws AND l.tenant_id = :tenant AND l.deleted_at IS NULL "
            "GROUP BY t ORDER BY t"
        ),
        {"ws": workspace_id, "tenant": user.tenant_id},
    ).mappings().all()
    return [dict(r) for r in rows]


def _links_with_tag(db: Session, workspace_id, tenant_id, tag: str):
    return db.query(Link).filter(
        Link.workspace_id == workspace_id, Link.tenant_id == tenant_id,
        Link.deleted_at.is_(None), Link.tags.contains([tag]),
    ).all()


def rename_tag(db: Session, user: User, workspace_id, old: str, new: str) -> int:
    _workspace_of_managed_link(db, user, workspace_id)
    old_c, new_c = clean_tags([old]), clean_tags([new])
    if not old_c or not new_c:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Enter valid tag names.")
    changed = 0
    for link in _links_with_tag(db, workspace_id, user.tenant_id, old_c[0]):
        tags = [new_c[0] if t == old_c[0] else t for t in link.tags]
        update_link(db, user, link.id, tags=list(dict.fromkeys(tags)), fields={"tags"})
        changed += 1
    return changed


def delete_tag(db: Session, user: User, workspace_id, tag: str) -> int:
    _workspace_of_managed_link(db, user, workspace_id)
    cleaned = clean_tags([tag])
    if not cleaned:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Enter a valid tag name.")
    changed = 0
    for link in _links_with_tag(db, workspace_id, user.tenant_id, cleaned[0]):
        update_link(db, user, link.id, tags=[t for t in link.tags if t != cleaned[0]], fields={"tags"})
        changed += 1
    return changed


# --------------------------------------------------------------------------- #
# activity
# --------------------------------------------------------------------------- #
def activity_for_link(db: Session, user: User, link_id) -> list[dict]:
    """Owner and workspace Coordinator only (a Member on someone else's link: 403)."""
    link = get_link_by_id(db, user, link_id)
    authorise_link_management(db, user, link)
    return link_activity.list_for_link(db, link.id)
