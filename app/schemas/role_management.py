from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class RoleUpdateRequest(BaseModel):
    role: Literal["ADMIN", "COORDINATOR", "MEMBER", "VIEWER"]


class RoleUpdateResponse(BaseModel):
    message: str
    user_id: UUID
    previous_role: str
    new_role: str
