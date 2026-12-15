# app/services/workspace_service.py

from datetime import datetime, timezone
from uuid import UUID

from fastapi import HTTPException, status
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
    return (
            current_user.role == "COORDINATOR"
            and workspace.created_by == current_user.id
    )


def get_accessible_workspaces(
    db: Session,
    current_user: User
):

    query = db.query(Workspace).filter(
        Workspace.tenant_id == current_user.tenant_id,
        Workspace.archived_at.is_(None)
    )

    # Coordinators can see only workspaces they created.
    if current_user.role == "COORDINATOR":
        return query.filter(
            Workspace.created_by == current_user.id
        ).order_by(
            Workspace.created_at.desc()
        ).all()

    # Members and Viewers can see assigned workspaces.
    if current_user.role in ("MEMBER", "VIEWER"):
        return query.join(
            WorkspaceMember,
            WorkspaceMember.workspace_id == Workspace.id
        ).filter(
            WorkspaceMember.user_id == current_user.id,
            WorkspaceMember.tenant_id == current_user.tenant_id
        ).order_by(
            Workspace.created_at.desc()
        ).all()

    # Admins do not manage or access workspaces through these APIs.
    return []

def create_workspace(
    db: Session,
    current_user: User,
    name: str,
    description: str | None
) -> Workspace:

    if current_user.role !="COORDINATOR":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Coordinators can create workspaces."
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
        description=description,
        created_by=current_user.id
    )

    db.add(workspace)
    db.commit()
    db.refresh(workspace)

    return workspace


def add_workspace_member(
    db: Session,
    current_user: User,
    workspace_id: UUID,
    target_user_id: UUID,
    workspace_role: str
) -> WorkspaceMember:

    workspace = get_workspace_or_404(db,workspace_id,current_user.tenant_id)
    if workspace.archived_at is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,detail="Cannot add members to an archived workspace.")
    if not can_manage_workspace(current_user, workspace):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,detail="You cannot manage members of this workspace.")

    if workspace_role not in ("MEMBER", "VIEWER"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Workspace role must be MEMBER or VIEWER."
        )

    target_user = db.query(User).filter(
        User.id == target_user_id,
        User.tenant_id == current_user.tenant_id
    ).first()

    if not target_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found in your company."
        )

    if target_user.role not in ("MEMBER", "VIEWER"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only company Members and Viewers can be assigned to a workspace."
        )

    if target_user.status != "ACTIVE" or not target_user.is_email_verified:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only active, verified users can be assigned."
        )

    existing_membership = db.query(WorkspaceMember).filter(
        WorkspaceMember.workspace_id == workspace.id,
        WorkspaceMember.user_id == target_user.id
    ).first()

    if existing_membership:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This user is already a member of the workspace."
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

    return membership


def remove_workspace_member(
    db: Session,
    current_user: User,
    workspace_id: UUID,
    target_user_id: UUID
):

    workspace = get_workspace_or_404(
        db,
        workspace_id,
        current_user.tenant_id
    )
    if workspace.archived_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot modify members of an archived workspace."
        )
    if not can_manage_workspace(current_user, workspace):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You cannot manage members of this workspace."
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
    workspace = get_workspace_or_404(
        db,
        workspace_id,
        current_user.tenant_id
    )

    if not can_manage_workspace(current_user, workspace):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You cannot view the member list of this workspace."
        )

    return db.query(WorkspaceMember).filter(
        WorkspaceMember.workspace_id == workspace.id,
        WorkspaceMember.tenant_id == current_user.tenant_id
    ).all()


def archive_workspace(
    db: Session,
    current_user: User,
    workspace_id: UUID
) -> Workspace:

    workspace = get_workspace_or_404(
        db,
        workspace_id,
        current_user.tenant_id
    )

    if not can_manage_workspace(current_user, workspace):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You cannot archive this workspace."
        )

    if workspace.archived_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Workspace is already archived."
        )

    workspace.archived_at = datetime.now(timezone.utc)

    db.commit()
    db.refresh(workspace)

    return workspace

