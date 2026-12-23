from pydantic import Field, BaseModel, ConfigDict
from typing import Optional
from uuid import UUID
from datetime import datetime
class AdminUserResponse(BaseModel):
    id: UUID
    full_name: str
    email: str
    role: str
    status: str
    is_email_verified: bool
    last_login_at: Optional[datetime] = None
    # Latest invitation for people who have not joined yet (PRD FRI7):
    # SENT / EXPIRED / REVOKED. None once the person is active.
    invite_status: Optional[str] = None
    invitation_id: Optional[UUID] = None
    invite_expires_at: Optional[datetime] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AdminUserListResponse(BaseModel):
    total: int
    limit: int
    offset: int
    users: list[AdminUserResponse]


class AdminUserActionResponse(BaseModel):
    message: str
    user_id: UUID
    status: str


class DisableUserRequest(BaseModel):
    """Optional reason, saved to the audit log (PRD FRI8)."""
    reason: str | None = Field(default=None, max_length=300)


class ResendInviteRequest(BaseModel):
    expiry_hours: int = Field(default=24)


class RevokeInviteRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=300)
