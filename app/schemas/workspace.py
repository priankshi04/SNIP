# app/schemas/workspace.py

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class WorkspaceCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    description: str | None = None


class WorkspaceResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    name: str
    description: str | None
    created_by: UUID | None
    created_at: datetime
    archived_at: datetime | None

    model_config = ConfigDict(from_attributes=True)


class WorkspaceMemberCreateRequest(BaseModel):
    user_id: UUID
    workspace_role: str = Field(pattern="^(MEMBER|VIEWER)$")



class WorkspaceMemberResponse(BaseModel):
    workspace_id: UUID
    user_id: UUID
    tenant_id: UUID
    workspace_role: str
    added_by_user_id: UUID | None
    added_at: datetime

    model_config = ConfigDict(from_attributes=True)

