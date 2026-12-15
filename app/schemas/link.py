from uuid import UUID
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, HttpUrl


class LinkCreateRequest(BaseModel):
    workspace_id: UUID
    destination_url: HttpUrl
    custom_alias: str | None = Field(
        default=None,
        min_length=1,
        max_length=40
    )

class LinkUpdateRequest(BaseModel):
    destination_url: HttpUrl

class LinkResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    workspace_id: UUID
    created_by: UUID
    destination_url: str
    short_code: str
    is_custom_alias: bool
    deleted_at: datetime | None
    created_at: datetime
    updated_at: datetime

class LinkShareCreateRequest(BaseModel):
    user_id: UUID
    expires_at: datetime | None = None


class LinkShareResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    link_id: UUID
    user_id: UUID
    shared_by: UUID
    tenant_id: UUID
    expires_at: datetime
    created_at: datetime
