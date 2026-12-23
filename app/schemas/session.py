from pydantic import BaseModel, Field


class RefreshTokenRequest(BaseModel):
    # optional: the web client sends it in the snip_refresh cookie instead
    refresh_token: str | None = Field(default=None, min_length=20)


class SessionTokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
