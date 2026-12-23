"""
Browser sessions in HttpOnly cookies, with CSRF protection.

The web app opts in by sending the header ``X-Snip-Client: web``. For such a request every place that issues or rotates session
tokens (``issue_login_tokens``, ``refresh_login_session``) hands them to ``deliver()``, and a small ASGI middleware adds the
cookies to that response. The token values then never appear in the response body, so page JavaScript can never read them:

    snip_access   the access token        HttpOnly  SameSite  Secure   (lives as long as the access token)
    snip_refresh  the refresh token       HttpOnly  SameSite  Secure   (lives as long as the session)
    snip_csrf     a random per-login token        readable  SameSite  Secure   (double-submit CSRF token)

Requests without that header (API clients, the test-suite, Swagger) behave exactly as before: tokens in the body, ``Authorization:
Bearer`` on requests, no cookies set.

CSRF: a request that is authenticated by a COOKIE and changes state (POST, PUT, PATCH, DELETE) must repeat the ``snip_csrf`` cookie in
the ``X-CSRF-Token`` header; another site can make the browser send the cookie but cannot read it to copy it into a header. A request
authenticated by an ``Authorization`` header is not exposed to CSRF (browsers never add that header on their own) and is exempt.
"""
import secrets
from contextvars import ContextVar

from fastapi import HTTPException, Request
from starlette.datastructures import Headers
from starlette.responses import Response

from app.core.config import settings

ACCESS_COOKIE = "snip_access"
REFRESH_COOKIE = "snip_refresh"
CSRF_COOKIE = "snip_csrf"
CSRF_HEADER = "x-csrf-token"
WEB_HEADER = "x-snip-client"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

_holder: ContextVar[dict | None] = ContextVar("snip_cookie_holder", default=None) #a variable that is separate for
# each request, even while many requests run at once


def is_web(request: Request) -> bool:
    return request.headers.get(WEB_HEADER, "").lower() == "web"


# --------------------------------------------------------------------------- writing (called by the services)
def deliver(tokens: dict, refresh_max_age: int) -> dict:
    """
    Register the tokens to be set as cookies on this response. For a web client returns the body WITHOUT the token values;
    for any other caller (no middleware, or no web header) returns the tokens unchanged.
    """
    holder = _holder.get()
    if holder is None or not holder["web"]:
        return tokens
    holder["tokens"] = {
        "access": tokens["access_token"], "refresh": tokens["refresh_token"],
        "access_max_age": int(tokens["expires_in"]), "refresh_max_age": int(refresh_max_age),
        "csrf": secrets.token_urlsafe(32),
    }
    holder["clear"] = False
    return {**tokens, "access_token": "", "refresh_token": "", "token_type": "cookie"}


def clear() -> None:
    """Ask for the three cookies to be deleted on this response (web clients only)."""
    holder = _holder.get()
    if holder is not None and holder["web"]:
        holder["clear"] = True
        holder.pop("tokens", None)


def _cookie_headers(holder: dict) -> list[tuple[bytes, bytes]]:
    r = Response()
    common = {"path": "/", "secure": settings.COOKIE_SECURE, "samesite": settings.COOKIE_SAMESITE}
    t = holder.get("tokens")
    if t:
        r.set_cookie(ACCESS_COOKIE, t["access"], max_age=t["access_max_age"], httponly=True, **common)
        r.set_cookie(REFRESH_COOKIE, t["refresh"], max_age=t["refresh_max_age"], httponly=True, **common)
        r.set_cookie(CSRF_COOKIE, t["csrf"], max_age=t["refresh_max_age"], httponly=False, **common)
    elif holder.get("clear"):
        for name, http_only in ((ACCESS_COOKIE, True), (REFRESH_COOKIE, True), (CSRF_COOKIE, False)):
            r.delete_cookie(name, path="/", secure=settings.COOKIE_SECURE, httponly=http_only, samesite=settings.COOKIE_SAMESITE)
    return [(k, v) for k, v in r.raw_headers if k == b"set-cookie"]


class SessionCookieMiddleware:
    """Pure ASGI (no body buffering): adds the Set-Cookie headers the services asked for to the response start."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        holder = {"web": Headers(scope=scope).get(WEB_HEADER, "").lower() == "web"}
        token = _holder.set(holder)

        async def send_with_cookies(message):
            if message["type"] == "http.response.start" and holder["web"]:
                extra = _cookie_headers(holder)
                if extra:
                    message = {**message, "headers": [*message.get("headers", []), *extra]}
            await send(message)

        try:
            await self.app(scope, receive, send_with_cookies)
        finally:
            _holder.reset(token)


# --------------------------------------------------------------------------- reading (called by the dependencies)
def require_csrf(request: Request) -> None:
    """403 unless the X-CSRF-Token header repeats the snip_csrf cookie. Only for requests authenticated by a cookie."""
    if request.method in SAFE_METHODS:
        return
    cookie = request.cookies.get(CSRF_COOKIE, "")
    header = request.headers.get(CSRF_HEADER, "")
    if not cookie or not header or not secrets.compare_digest(cookie, header):
        raise HTTPException(status_code=403, detail="CSRF token missing or invalid.")
