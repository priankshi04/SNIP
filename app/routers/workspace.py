# app/routers/workspace.py

from uuid import UUID
from sqlalchemy import text
from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.core.dependencies import get_current_user

from app.models.user import User

from app.schemas.workspace import (
    WorkspaceCreateRequest,
    WorkspaceResponse,
    WorkspaceMemberCreateRequest,
    WorkspaceMemberResponse,
)

from app.services.workspace_service import (
    get_accessible_workspaces,
    create_workspace,
    add_workspace_member,
    remove_workspace_member,
    list_workspace_members,
    archive_workspace
)


router = APIRouter(
    prefix="/workspaces",
    tags=["Workspaces"]
)


@router.get(
    "",
    response_model=list[WorkspaceResponse]
)
def list_workspaces(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):

    return get_accessible_workspaces(db, current_user)


@router.post(
    "",
    response_model=WorkspaceResponse,
    status_code=status.HTTP_201_CREATED
)
def create_new_workspace(
    request: WorkspaceCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):

    return create_workspace(
        db=db,
        current_user=current_user,
        name=request.name.strip(),
        description=request.description
    )


@router.post(
    "/{workspace_id}/members",
    response_model=WorkspaceMemberResponse,
    status_code=status.HTTP_201_CREATED
)
def assign_workspace_member(
    workspace_id: UUID,
    request: WorkspaceMemberCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):

    return add_workspace_member(
        db=db,
        current_user=current_user,
        workspace_id=workspace_id,
        target_user_id=request.user_id,
        workspace_role=request.workspace_role
    )


@router.delete(
    "/{workspace_id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT
)
def remove_member_from_workspace(
    workspace_id: UUID,
    user_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):

    remove_workspace_member(
        db=db,
        current_user=current_user,
        workspace_id=workspace_id,
        target_user_id=user_id
    )

    return None

@router.get(
    "/{workspace_id}/members",
    response_model=list[WorkspaceMemberResponse]
)
def get_workspace_members(
    workspace_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):

    return list_workspace_members(
        db=db,
        current_user=current_user,
        workspace_id=workspace_id
    )


@router.patch(
    "/{workspace_id}/archive",
    response_model=WorkspaceResponse
)
def archive_existing_workspace(workspace_id: UUID,db: Session = Depends(get_db),current_user: User = Depends(get_current_user)):

    return archive_workspace(
        db=db,
        current_user=current_user,
        workspace_id=workspace_id
    )
