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
    title: str | None = Field(default=None, max_length=200)
    tags: list[str] = Field(default_factory=list, max_length=10)

class LinkUpdateRequest(BaseModel):
    # send only what changes. The short code never changes.
    destination_url: HttpUrl | None = None
    title: str | None = Field(default=None, max_length=200)
    tags: list[str] | None = Field(default=None, max_length=10)

class LinkResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    workspace_id: UUID
    created_by: UUID
    owner_name: str | None = None
    owner_disabled: bool = False
    destination_url: str
    short_code: str
    is_custom_alias: bool
    title: str | None = None
    tags: list[str] = []
    click_count: int = 0
    deleted_at: datetime | None
    purge_at: datetime | None = None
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


class SharedWithMeResponse(BaseModel):
    """One row of the Viewer's "Shared with me" page (FRS5)."""
    share_id: UUID
    link: LinkResponse
    workspace_name: str | None
    shared_by_name: str
    shared_at: datetime
    expires_at: datetime


class LinkShareDetailResponse(BaseModel):
    """A single-link share as shown under "Who can see this link"."""
    share_id: UUID
    user_id: UUID
    full_name: str
    email: str
    shared_by: UUID
    shared_by_name: str
    expires_at: datetime
    created_at: datetime


class ShareCandidateResponse(BaseModel):
    """Share-picker row. ``eligible=False`` rows are shown greyed out."""
    user_id: UUID
    full_name: str
    email: str
    role: str
    status: str
    eligible: bool
    reason: str | None = None


class ClickPoint(BaseModel):
    date: str
    clicks: int


class CountRow(BaseModel):
    name: str
    clicks: int


class LinkStatsResponse(BaseModel):
    link_id: UUID
    days: int
    total_clicks: int
    clicks_in_range: int
    unique_visitors: int
    by_day: list[ClickPoint]
    top_referrers: list[CountRow]
    devices: list[CountRow]
    countries: list[CountRow]


class RedirectTraceStep(BaseModel):
    name: str
    ok: bool
    detail: str


class RedirectTraceResponse(BaseModel):
    short_url: str
    steps: list[RedirectTraceStep]
    counted_as_click: bool


class OwnerChangeRequest(BaseModel):
    user_id: UUID


class OwnerCandidateResponse(BaseModel):
    user_id: UUID
    full_name: str
    email: str
    role: str


class BulkLinkRequest(BaseModel):
    action: str = Field(pattern="^(trash|add_tag|change_owner)$")
    link_ids: list[UUID] = Field(min_length=1, max_length=200)
    tag: str | None = Field(default=None, max_length=30)
    user_id: UUID | None = None


class BulkSkipped(BaseModel):
    link_id: UUID
    reason: str


class BulkLinkResponse(BaseModel):
    action: str
    done: int
    skipped: list[BulkSkipped]


class TagCount(BaseModel):
    tag: str
    count: int


class TagRenameRequest(BaseModel):
    old: str = Field(min_length=1, max_length=30)
    new: str = Field(min_length=1, max_length=30)


class TagDeleteRequest(BaseModel):
    tag: str = Field(min_length=1, max_length=30)


class ActivityResponse(BaseModel):
    id: UUID
    actor_name: str
    action: str
    details: dict | None = None
    created_at: datetime
