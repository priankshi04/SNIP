from pydantic import BaseModel, EmailStr, Field
from typing import Literal


class InvitationCreateRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=150)
    email: EmailStr
    role: Literal["COORDINATOR", "MEMBER", "VIEWER"]
    expiry_hours: Literal[24, 48, 168] = 24
    note: str | None = Field(default=None, max_length=500)


class InvitationCreateResponse(BaseModel):
    message: str
    user_id: str
    invitation_id: str
    email: EmailStr
    role: str
    expires_in_hours: int


class InvitationRegenerateRequest(BaseModel):
    expiry_hours: Literal[24, 48, 168] = 24


class AcceptInvitationRequest(BaseModel):
    token: str = Field(min_length=20)
    new_password: str = Field(min_length=1, max_length=72)


class VerifyInvitationRequest(BaseModel):
    token: str = Field(min_length=20)
