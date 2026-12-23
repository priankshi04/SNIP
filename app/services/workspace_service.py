# app/services/workspace_service.py

from datetime import datetime, timezone
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.models.user import User
from app.models.workspace import Workspace
from app.models.workspace_member import WorkspaceMember


def get_workspace_or_404(
    db: Session,
    workspace_id: UUID,
    tenant_id: UUID
) -> Workspace:
    workspace = db.query(Workspace).filter(
        Workspace.id == workspace_id,
        Workspace.tenant_id == tenant_id
    ).first()

    if not workspace:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workspace not found."
        )

    return workspace


def can_manage_workspace(
    current_user: User,
    workspace: Workspace
) -> bool:
    """Only the Coordinator who created the workspace can manage it."""
    return (
        current_user.role == "COORDINATOR"
        and workspace.created_by == current_user.id
        and workspace.tenant_id == current_user.tenant_id
    )


def require_coordinator(current_user: User) -> None:
    if current_user.role != "COORDINATOR":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Coordinators can access this workspace operation."
        )


def require_workspace_manager(
    current_user: User,
    workspace: Workspace
) -> None:
    if not can_manage_workspace(current_user, workspace):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You cannot manage this workspace."
        )


def decorate_workspaces(db: Session, current_user: User, workspaces):
    """Add link count, people count, coordinator name and the caller's role badge."""
    from sqlalchemy import func

    from app.models.link import Link

    items = list(workspaces)
    ids = [w.id for w in items]
    if not ids:
        return items

    link_counts = dict(
        db.query(Link.workspace_id, func.count())
        .filter(Link.workspace_id.in_(ids), Link.deleted_at.is_(None))
        .group_by(Link.workspace_id).all()
    )
    member_counts = dict(
        db.query(WorkspaceMember.workspace_id, func.count())
        .filter(WorkspaceMember.workspace_id.in_(ids))
        .group_by(WorkspaceMember.workspace_id).all()
    )
    names = dict(
        db.query(User.id, User.full_name)
        .filter(User.id.in_({w.created_by for w in items if w.created_by}))
        .all()
    )
    roles = {
        wid: role
        for wid, role in db.query(WorkspaceMember.workspace_id, WorkspaceMember.workspace_role)
        .filter(
            WorkspaceMember.workspace_id.in_(ids),
            WorkspaceMember.user_id == current_user.id
        ).all()
    }

    for w in items:
        w.link_count = int(link_counts.get(w.id, 0))
        w.member_count = int(member_counts.get(w.id, 0))
        w.coordinator_name = names.get(w.created_by)
        w.my_role = (
            "COORDINATOR" if w.created_by == current_user.id
            else roles.get(w.id)
        )
        if not hasattr(w, "skipped_members"):
            w.skipped_members = []

    return items


def get_accessible_workspaces(
    db: Session,
    current_user: User
):
    return decorate_workspaces(
        db, current_user, _accessible_workspaces(db, current_user)
    )


def _accessible_workspaces(
    db: Session,
    current_user: User
):
    query = db.query(Workspace).filter(
        Workspace.tenant_id == current_user.tenant_id,
        Workspace.archived_at.is_(None)
    )

    if current_user.role == "COORDINATOR":
        return query.filter(
            Workspace.created_by == current_user.id
        ).order_by(
            Workspace.created_at.desc()
        ).all()

    if current_user.role in ("MEMBER", "VIEWER"):
        return query.join(
            WorkspaceMember,
            (WorkspaceMember.workspace_id == Workspace.id)
            & (WorkspaceMember.tenant_id == Workspace.tenant_id)
        ).filter(
            WorkspaceMember.user_id == current_user.id,
            WorkspaceMember.tenant_id == current_user.tenant_id
        ).order_by(
            Workspace.created_at.desc()
        ).all()

    # Admins must not use workspace APIs.
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Admins do not have access to workspace APIs."
    )


def create_workspace(
    db: Session,
    current_user: User,
    name: str,
    description: str | None,
    members: list | None = None
) -> Workspace:
    require_coordinator(current_user)

    name = name.strip()

    if not name:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Workspace name cannot be empty."
        )

    existing_workspace = db.query(Workspace).filter(
        Workspace.tenant_id == current_user.tenant_id,
        Workspace.name == name
    ).first()

    if existing_workspace:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A workspace with this name already exists."
        )

    workspace = Workspace(
        tenant_id=current_user.tenant_id,
        name=name,
        description=description.strip() if description else None,
        created_by=current_user.id
    )

    db.add(workspace)
    db.commit()
    db.refresh(workspace)

    # FRW1: initial people. Anyone who is not an active person of this company
    # is skipped (and reported) rather than failing the whole create.
    skipped: list[str] = []
    for person in members or []:
        try:
            add_workspace_member(
                db=db,
                current_user=current_user,
                workspace_id=workspace.id,
                email=str(person.email),
                workspace_role=person.workspace_role
            )
        except HTTPException:
            db.rollback()
            skipped.append(str(person.email))

    db.refresh(workspace)
    decorate_workspaces(db, current_user, [workspace])
    workspace.skipped_members = skipped

    return workspace


def search_eligible_workspace_members(
    db: Session,
    current_user: User,
    workspace_id: UUID,
    search: str,
    limit: int = 20
):
    """
    Find active Members and Viewers in the Coordinator's tenant
    who have not already been assigned to this workspace.

    Search matches full name or email.
    """
    require_coordinator(current_user)

    workspace = get_workspace_or_404(db,workspace_id,current_user.tenant_id)
    require_workspace_manager(current_user, workspace)

    if workspace.archived_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot search members for an archived workspace."
        )

    search = search.strip()

    if not search:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Enter a name or email address to search."
        )

    # Keep the result size bounded.
    limit = max(1, min(limit, 50))
    search_pattern = f"%{search}%"

    existing_membership = db.query(WorkspaceMember).filter(
        WorkspaceMember.workspace_id == workspace.id,
        WorkspaceMember.user_id == User.id,
        WorkspaceMember.tenant_id == current_user.tenant_id
    ).exists()

    users = db.query(User).filter(
        User.tenant_id == current_user.tenant_id,
        User.role.in_(("MEMBER", "VIEWER")),
        User.status == "ACTIVE",
        or_(
            User.full_name.ilike(search_pattern),
            User.email.ilike(search_pattern)
        ),
        ~existing_membership
    ).order_by(
        User.full_name.asc()
    ).limit(limit).all()

    return [
        {
            "user_id": user.id,
            "full_name": user.full_name,
            "email": user.email,
            "company_role": user.role
        }
        for user in users
    ]


def add_workspace_member(
    db: Session,
    current_user: User,
    workspace_id: UUID,
    email: str | None,
    workspace_role: str,
    user_id: UUID | None = None
):
    require_coordinator(current_user)

    workspace = get_workspace_or_404(
        db,
        workspace_id,
        current_user.tenant_id
    )
    require_workspace_manager(current_user, workspace)

    if workspace.archived_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot add members to an archived workspace."
        )

    if workspace_role not in ("MEMBER", "VIEWER"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Workspace role must be MEMBER or VIEWER."
        )

    if user_id is not None:
        target_user = db.query(User).filter(
            User.tenant_id == current_user.tenant_id,
            User.id == user_id
        ).first()
    else:
        normalized_email = (email or "").strip().lower()

        # Exact, case-insensitive match. (ilike would treat % and _ as wildcards.)
        target_user = db.query(User).filter(
            User.tenant_id == current_user.tenant_id,
            func.lower(User.email) == normalized_email
        ).first()

    if not target_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found in your company."
        )

    if target_user.role not in ("MEMBER", "VIEWER"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only company Members and Viewers can be assigned."
        )

    if target_user.status != "ACTIVE":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only active users can be assigned."
        )

    existing_membership = db.query(WorkspaceMember).filter(
        WorkspaceMember.workspace_id == workspace.id,
        WorkspaceMember.user_id == target_user.id,
        WorkspaceMember.tenant_id == current_user.tenant_id
    ).first()

    if existing_membership:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This user is already assigned to the workspace."
        )

    membership = WorkspaceMember(
        workspace_id=workspace.id,
        user_id=target_user.id,
        tenant_id=current_user.tenant_id,
        workspace_role=workspace_role,
        added_by_user_id=current_user.id
    )

    db.add(membership)
    db.commit()
    db.refresh(membership)

    return {
        "workspace_id": workspace.id,
        "workspace_name": workspace.name,
        "user_id": target_user.id,
        "full_name": target_user.full_name,
        "email": target_user.email,
        "company_role": target_user.role,
        "workspace_role": membership.workspace_role,
        "added_by_user_id": membership.added_by_user_id,
        "added_at": membership.added_at
    }


def remove_workspace_member(
    db: Session,
    current_user: User,
    workspace_id: UUID,
    target_user_id: UUID
) -> None:
    require_coordinator(current_user)

    workspace = get_workspace_or_404(
        db,
        workspace_id,
        current_user.tenant_id
    )
    require_workspace_manager(current_user, workspace)

    if workspace.archived_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot modify members of an archived workspace."
        )

    membership = db.query(WorkspaceMember).filter(
        WorkspaceMember.workspace_id == workspace.id,
        WorkspaceMember.user_id == target_user_id,
        WorkspaceMember.tenant_id == current_user.tenant_id
    ).first()

    if not membership:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workspace membership not found."
        )

    db.delete(membership)
    db.commit()


def list_workspace_members(
    db: Session,
    current_user: User,
    workspace_id: UUID
):
    require_coordinator(current_user)

    workspace = get_workspace_or_404(
        db,
        workspace_id,
        current_user.tenant_id
    )
    require_workspace_manager(current_user, workspace)

    rows = db.query(WorkspaceMember,User).join(User,(User.id == WorkspaceMember.user_id)
        & (User.tenant_id == WorkspaceMember.tenant_id)
    ).filter(WorkspaceMember.workspace_id == workspace.id,
        WorkspaceMember.tenant_id == current_user.tenant_id
    ).order_by(
        User.full_name.asc()
    ).all()

    return [
        {
            "workspace_id": workspace.id,
            "workspace_name": workspace.name,
            "user_id": user.id,
            "full_name": user.full_name,
            "email": user.email,
            "company_role": user.role,
            "workspace_role": membership.workspace_role,
            "added_by_user_id": membership.added_by_user_id,
            "added_at": membership.added_at
        }
        for membership, user in rows
    ]


def archive_workspace(
    db: Session,
    current_user: User,
    workspace_id: UUID
) -> Workspace:
    require_coordinator(current_user)

    workspace = get_workspace_or_404(
        db,
        workspace_id,
        current_user.tenant_id
    )
    require_workspace_manager(current_user, workspace)

    if workspace.archived_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Workspace is already archived."
        )

    workspace.archived_at = datetime.now(timezone.utc)

    db.commit()
    db.refresh(workspace)

    return decorate_workspaces(db, current_user, [workspace])[0]

# --------------------------------------------------------------------------- #
# People page (screen C6): Option A rows incl. locked ones + Option B shares
# --------------------------------------------------------------------------- #
def people_overview(db: Session, current_user: User, workspace_id: UUID) -> dict:
    """
    ``locked``: the Coordinator who owns the workspace and the company's Admins,
    shown but never removable here. ``shared_viewers``: Viewers who hold an
    unexpired single-link share (Option B) on links of this workspace and are not
    workspace members (members already see every link).
    """
    from sqlalchemy.orm import aliased

    from app.models.link import Link
    from app.models.link_share import LinkShare

    require_coordinator(current_user)
    workspace = get_workspace_or_404(db, workspace_id, current_user.tenant_id)
    require_workspace_manager(current_user, workspace)

    coordinator = db.query(User).filter(User.id == workspace.created_by).first()
    admins = (
        db.query(User)
        .filter(User.tenant_id == current_user.tenant_id, User.role == "ADMIN", User.status == "ACTIVE")
        .order_by(User.full_name.asc())
        .all()
    )
    locked = []
    if coordinator:
        locked.append({"user_id": coordinator.id, "full_name": coordinator.full_name,
                       "email": coordinator.email, "role": "COORDINATOR",
                       "is_you": coordinator.id == current_user.id})
    locked += [{"user_id": a.id, "full_name": a.full_name, "email": a.email,
                "role": "ADMIN", "is_you": False} for a in admins]

    member_ids = {
        r[0] for r in db.query(WorkspaceMember.user_id).filter(
            WorkspaceMember.workspace_id == workspace.id,
            WorkspaceMember.tenant_id == current_user.tenant_id,
        ).all()
    }

    sharer = aliased(User)
    viewer = aliased(User)
    rows = (
        db.query(LinkShare, Link, viewer, sharer)
        .join(Link, (Link.id == LinkShare.link_id) & (Link.tenant_id == LinkShare.tenant_id))
        .join(viewer, viewer.id == LinkShare.user_id)
        .join(sharer, sharer.id == LinkShare.shared_by)
        .filter(
            Link.workspace_id == workspace.id,
            Link.deleted_at.is_(None),
            LinkShare.tenant_id == current_user.tenant_id,
            LinkShare.expires_at > func.now(),
        )
        .order_by(viewer.full_name.asc(), Link.short_code.asc())
        .all()
    )

    people: dict = {}
    for share, link, v, by in rows:
        if v.id in member_ids:
            continue
        entry = people.setdefault(v.id, {
            "user_id": v.id, "full_name": v.full_name, "email": v.email, "status": v.status, "links": [],
        })
        entry["links"].append({
            "link_id": link.id, "short_code": link.short_code, "title": link.title,
            "shared_by_name": by.full_name, "expires_at": share.expires_at,
        })

    return {"locked": locked, "shared_viewers": list(people.values())}


def remove_viewer_shares(db: Session, current_user: User, workspace_id: UUID, viewer_id: UUID) -> int:
    """"Remove shares" on the People page: every single-link share this Viewer holds in the workspace."""
    from app.models.link import Link
    from app.models.link_share import LinkShare
    from app.services import link_activity

    require_coordinator(current_user)
    workspace = get_workspace_or_404(db, workspace_id, current_user.tenant_id)
    require_workspace_manager(current_user, workspace)

    viewer = db.query(User).filter(User.id == viewer_id, User.tenant_id == current_user.tenant_id).first()
    shares = (
        db.query(LinkShare, Link)
        .join(Link, (Link.id == LinkShare.link_id) & (Link.tenant_id == LinkShare.tenant_id))
        .filter(
            LinkShare.user_id == viewer_id,
            LinkShare.tenant_id == current_user.tenant_id,
            Link.workspace_id == workspace.id,
        )
        .all()
    )
    for share, link in shares:
        db.delete(share)
        link_activity.record(db, current_user, link.id, "share_removed",
                             {"with": viewer.full_name if viewer else None})
    db.commit()
    return len(shares)
