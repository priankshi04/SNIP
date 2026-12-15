from pydantic import BaseModel, ConfigDict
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
