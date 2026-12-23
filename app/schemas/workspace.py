from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator


class InitialWorkspaceMember(BaseModel):
    email: EmailStr
    workspace_role: Literal["MEMBER", "VIEWER"]


class WorkspaceCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    description: str | None = None
    members: list[InitialWorkspaceMember] = Field(default_factory=list, max_length=100)


class WorkspaceResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    name: str
    description: str | None
    created_by: UUID | None
    created_at: datetime
    archived_at: datetime | None

    # Shown on the workspace cards (FRW3)
    link_count: int = 0
    member_count: int = 0
    coordinator_name: str | None = None
    my_role: str | None = None
    skipped_members: list[str] = []

    model_config = ConfigDict(from_attributes=True)


class WorkspaceMemberCreateRequest(BaseModel):
    """
    Add a person to a workspace. The UI sends the person's ``email`` (picked from
    the name/email search); API clients may send ``user_id`` instead. One of the
    two is required.
    """
    email: EmailStr | None = None
    user_id: UUID | None = None
    workspace_role: Literal["MEMBER", "VIEWER"]

    @model_validator(mode="after")
    def require_email_or_user_id(self):
        if self.email is None and self.user_id is None:
            raise ValueError("Provide the person's email address.")
        return self


class WorkspaceMemberResponse(BaseModel):
    workspace_id: UUID
    workspace_name: str

    user_id: UUID
    full_name: str
    email: EmailStr
    company_role: str

    workspace_role: Literal["MEMBER", "VIEWER"]
    added_by_user_id: UUID | None
    added_at: datetime


class EligibleWorkspaceMemberResponse(BaseModel):
    user_id: UUID
    full_name: str
    email: EmailStr
    company_role: Literal["MEMBER", "VIEWER"]

    model_config = ConfigDict(from_attributes=True)


class LockedPersonResponse(BaseModel):
    user_id: UUID
    full_name: str
    email: str
    role: str
    is_you: bool = False


class SharedLinkRow(BaseModel):
    link_id: UUID
    short_code: str
    title: str | None = None
    shared_by_name: str
    expires_at: datetime


class SharedViewerResponse(BaseModel):
    user_id: UUID
    full_name: str
    email: str
    status: str
    links: list[SharedLinkRow]


class PeopleOverviewResponse(BaseModel):
    locked: list[LockedPersonResponse]
    shared_viewers: list[SharedViewerResponse]
