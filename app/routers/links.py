import logging
import re
from datetime import datetime, timezone
from html import escape
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, InterfaceError, OperationalError
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.messaging import click_publisher
from app.messaging.envelope import make_envelope
from app.database.connection import get_db
from app.models.user import User
from app.schemas.link import (
    ActivityResponse,
    BulkLinkRequest,
    BulkLinkResponse,
    OwnerCandidateResponse,
    OwnerChangeRequest,
    TagCount,
    TagDeleteRequest,
    TagRenameRequest,
    LinkCreateRequest,
    LinkResponse,
    LinkShareCreateRequest,
    LinkShareDetailResponse,
    LinkShareResponse,
    LinkStatsResponse,
    LinkUpdateRequest,
    RedirectTraceResponse,
    ShareCandidateResponse,
    SharedWithMeResponse,
)
from app.services.link_service import (
    create_link,
    create_link_share,
    delete_link,
    export_link_clicks_csv,
    get_link_by_id,
    get_link_stats,
    list_trash,
    restore_link,
    trace_redirect,
    get_workspace_links,
    list_link_shares,
    list_shared_with_me,
    remove_link_share,
    search_share_candidates,
    update_link,
    with_owner_names,
)
from app.services import link_management_service as mgmt
from app.services.qr_service import get_or_create_qr_image, make_qr_svg
from app.services import link_cache, spike_service
from app.core.config import settings
from app.services.rate_limit_service import (
    check_limits,
    get_client_ip,
    hash_ip,
    redirect_limits,
    set_headers,
)

logger = logging.getLogger("SNIP.redirect")

redirect_router = APIRouter()
router = APIRouter(
    prefix="/links",
    tags=["Links"]
)



# authenticated link API


@router.post("", response_model=LinkResponse, status_code=status.HTTP_201_CREATED)
def create_new_link(
    request: LinkCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return with_owner_names(db, create_link(
        db=db,
        current_user=current_user,
        workspace_id=request.workspace_id,
        destination_url=str(request.destination_url),
        custom_alias=request.custom_alias,
        title=request.title,
        tags=request.tags
    ))


# NOTE: static paths must be declared before "/{link_id}".
@router.post("/bulk", response_model=BulkLinkResponse)
def bulk_links(
    request: BulkLinkRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Coordinator bulk actions: move to Trash, add a tag, change owner."""
    return mgmt.bulk_action(db, current_user, request.action, request.link_ids,
                            tag=request.tag, owner_id=request.user_id)


@router.get("/workspace/{workspace_id}/owner-candidates", response_model=list[OwnerCandidateResponse])
def link_owner_candidates(
    workspace_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    return mgmt.owner_candidates(db, current_user, workspace_id)


@router.get("/workspace/{workspace_id}/tags", response_model=list[TagCount])
def workspace_tags(
    workspace_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    return mgmt.list_tags(db, current_user, workspace_id)


@router.post("/workspace/{workspace_id}/tags/rename")
def rename_workspace_tag(
    workspace_id: UUID,
    request: TagRenameRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    return {"changed": mgmt.rename_tag(db, current_user, workspace_id, request.old, request.new)}


@router.post("/workspace/{workspace_id}/tags/delete")
def delete_workspace_tag(
    workspace_id: UUID,
    request: TagDeleteRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    return {"changed": mgmt.delete_tag(db, current_user, workspace_id, request.tag)}


@router.get("/workspace/{workspace_id}", response_model=list[LinkResponse])
def list_workspace_links(
    workspace_id: UUID,
    q: str | None = Query(default=None, max_length=200),
    owner_id: UUID | None = None,
    tag: str | None = Query(default=None, max_length=30),
    sort: str = Query(default="newest", pattern="^(newest|oldest|clicks)$"),
    owner_disabled: bool = False,
    limit: int = Query(default=1000, ge=1, le=5000),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    return with_owner_names(db, get_workspace_links(
        db=db,
        current_user=current_user,
        workspace_id=workspace_id,
        q=q,
        owner_id=owner_id,
        tag=tag,
        sort=sort,
        owner_disabled=owner_disabled,
        limit=limit,
        offset=offset
    ))


@router.get("/workspace/{workspace_id}/trash", response_model=list[LinkResponse])
def list_workspace_trash(
    workspace_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Trash: Coordinators see the workspace's, Members their own (30 days)."""
    return with_owner_names(db, list_trash(
        db=db, current_user=current_user, workspace_id=workspace_id
    ))


# NOTE: static paths must be declared before "/{link_id}".
@router.get("/shared-with-me", response_model=list[SharedWithMeResponse])
def shared_with_me(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Single-link shares the signed-in Viewer has received (no UUIDs needed)."""
    rows = list_shared_with_me(db=db, current_user=current_user)
    with_owner_names(db, [r["link"] for r in rows])
    return rows


@router.get("/{link_id}", response_model=LinkResponse)
def retrieve_link(
    link_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    return with_owner_names(
        db, get_link_by_id(db=db, current_user=current_user, link_id=link_id)
    )


@router.patch("/{link_id}", response_model=LinkResponse)
def update_existing_link(
    link_id: UUID,
    request: LinkUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    return with_owner_names(db, update_link(
        db=db,
        current_user=current_user,
        link_id=link_id,
        destination_url=str(request.destination_url) if request.destination_url else None,
        title=request.title,
        tags=request.tags,
        fields=set(request.model_fields_set)
    ))


@router.delete("/{link_id}", response_model=LinkResponse)
def delete_existing_link(
    link_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Move to Trash: the short link answers 410 from the next request."""
    return with_owner_names(db, delete_link(
        db=db, current_user=current_user, link_id=link_id
    ))


@router.post("/{link_id}/owner", response_model=LinkResponse)
def change_link_owner(
    link_id: UUID,
    request: OwnerChangeRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Change owner / reassign (Coordinator of the workspace only)."""
    return with_owner_names(db, mgmt.change_owner(db, current_user, link_id, request.user_id))


@router.get("/{link_id}/activity", response_model=list[ActivityResponse])
def link_activity_history(
    link_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Owner and workspace Coordinator only; others get 403."""
    return mgmt.activity_for_link(db, current_user, link_id)


@router.post("/{link_id}/restore", response_model=LinkResponse)
def restore_existing_link(
    link_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    return with_owner_names(db, restore_link(
        db=db, current_user=current_user, link_id=link_id
    ))


@router.get("/{link_id}/stats", response_model=LinkStatsResponse)
def link_stats(
    link_id: UUID,
    days: int = Query(default=30, ge=1, le=365),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    return get_link_stats(db=db, current_user=current_user, link_id=link_id, days=days)


@router.get("/{link_id}/clicks.csv")
def link_clicks_csv(
    link_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    filename, body = export_link_clicks_csv(db=db, current_user=current_user, link_id=link_id)
    return Response(
        content=body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


@router.post("/{link_id}/test-redirect", response_model=RedirectTraceResponse)
def test_redirect(
    link_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Trace of what a visitor would get. Never counted as a click."""
    return trace_redirect(db=db, current_user=current_user, link_id=link_id)


@router.get("/{link_id}/shares", response_model=list[LinkShareDetailResponse])
def get_link_shares(
    link_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    return list_link_shares(db=db, current_user=current_user, link_id=link_id)


@router.get("/{link_id}/share-candidates", response_model=list[ShareCandidateResponse])
def get_share_candidates(
    link_id: UUID,
    search: str = Query(default="", max_length=100),
    limit: int = Query(default=20, ge=1, le=50),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Share picker: search Viewers by name or e-mail instead of pasting a UUID."""
    return search_share_candidates(
        db=db,
        current_user=current_user,
        link_id=link_id,
        search=search,
        limit=limit
    )


@router.post("/{link_id}/shares", response_model=LinkShareResponse, status_code=status.HTTP_201_CREATED)
def share_link(
    link_id: UUID,
    request: LinkShareCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    return create_link_share(
        db=db,
        current_user=current_user,
        link_id=link_id,
        recipient_user_id=request.user_id,
        expires_at=request.expires_at
    )


@router.delete("/{link_id}/shares/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_link_share(
    link_id: UUID,
    user_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    remove_link_share(
        db=db,
        current_user=current_user,
        link_id=link_id,
        recipient_user_id=user_id
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{link_id}/qr")
@router.get("/{link_id}/qr.png")
def get_link_qr(
    link_id: UUID,
    download: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    link = get_link_by_id(db=db, current_user=current_user, link_id=link_id)
    image_data = get_or_create_qr_image(link)
    disposition = "attachment" if download else "inline"

    return Response(
        content=image_data,
        media_type="image/png",
        headers={"Content-Disposition": f'{disposition}; filename="{link.short_code}-qr.png"'}
    )


@router.get("/{link_id}/qr.svg")
def get_link_qr_svg(
    link_id: UUID,
    download: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    link = get_link_by_id(db=db, current_user=current_user, link_id=link_id)
    disposition = "attachment" if download else "inline"

    return Response(
        content=make_qr_svg(link),
        media_type="image/svg+xml",
        headers={"Content-Disposition": f'{disposition}; filename="{link.short_code}-qr.svg"'}
    )



# public redirect  GET /<code>   GET /<code>+
# Link-preview bots (WhatsApp, Instagram, Slack, ...) get the 302 but are not
# counted as clicks (FRR7). HEAD requests are never counted either.
_BOT_UA = re.compile(
    r"(whatsapp|facebookexternalhit|facebot|instagram|slackbot|slack-imgproxy|"
    r"twitterbot|telegrambot|linkedinbot|discordbot|skypeuripreview|googlebot|"
    r"bingbot|applebot|embedly|pinterestbot|crawler|spider|\bbot\b|preview)",
    re.IGNORECASE,
)

_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>{title}</title>
<style>
 body{{font-family:system-ui,sans-serif;background:#f8fafc;color:#0f172a;margin:0;
      display:grid;place-items:center;min-height:100vh}}
 main{{background:#fff;border:1px solid #e2e8f0;border-radius:16px;padding:32px;
      max-width:420px;margin:16px}}
 h1{{font-size:20px;margin:0 0 8px}} p{{color:#475569;line-height:1.5}}
 .code{{font-family:ui-monospace,monospace;background:#f1f5f9;padding:2px 6px;border-radius:6px}}
 a.btn{{display:inline-block;margin-top:12px;background:#4f46e5;color:#fff;
       padding:10px 16px;border-radius:10px;text-decoration:none}}
 small{{color:#64748b}}
</style></head><body><main>{body}</main></body></html>"""


def _page(status_code: int, title: str, body: str, headers: dict | None = None) -> HTMLResponse:
    base = {"Cache-Control": "no-store"}
    base.update(headers or {})
    return HTMLResponse(
        _PAGE.format(title=escape(title), body=body),
        status_code=status_code,
        headers=base,
    )


def _device(user_agent: str) -> str:
    ua = user_agent.lower()
    if "iphone" in ua or "ipad" in ua or "ios" in ua:
        return "iOS"
    if "android" in ua:
        return "Android"
    if "windows" in ua:
        return "Windows"
    if "mac os" in ua or "macintosh" in ua:
        return "macOS"
    if "linux" in ua:
        return "Linux"
    return "Other"


def _referrer(request: Request) -> str | None:
    raw = request.headers.get("referer")
    if not raw:
        return None
    host = urlsplit(raw).hostname
    return host[:255] if host else None


def _publish_click(request: Request, row) -> None:
    """
     the redirect never writes to Postgres. It publishes ``click.recorded`` (with
    publisher confirms) and carries on; if RabbitMQ is down the click is buffered locally
    . ``submit`` never raises, so a lost click can never break a redirect.
    """
    click_publisher.submit(make_envelope(
        "click.recorded",
        row.get("tenant_id"),
        {
            "link_id": str(row["id"]),
            "clicked_at": datetime.now(timezone.utc).isoformat(),
            "referrer": _referrer(request),
            "device": _device(request.headers.get("user-agent", "")),
            "ip_hash": hash_ip(get_client_ip(request)),
        },
    ))


@redirect_router.api_route("/{short_code}", methods=["GET", "HEAD"], include_in_schema=False)
def redirect_short_link(
    short_code: str,
    request: Request,
    db: Session = Depends(get_db)
):
    is_preview = short_code.endswith("+")
    code = short_code[:-1] if is_preview else short_code

    # 1. Rate limit (Redis, one round trip). Redirects fail open (FR-RL4).
    limit = check_limits(redirect_limits(request, code), fail_open=True)
    rate_headers = {
        "RateLimit-Limit": str(limit.limit),
        "RateLimit-Remaining": str(limit.remaining),
        "RateLimit-Reset": str(limit.reset),
    }

    if not limit.allowed:
        if limit.limit == settings.RATE_LIMIT_REDIRECT_PER_CODE_PER_MIN and not limit.errored:
            cached = link_cache.get_cached(code)                       # FR-RL: the Coordinator sees an alert
            if cached:
                spike_service.note_code_limited(cached.get("id"), cached.get("tenant_id"))
        return _page(
            429,
            "Too many requests",
            "<h1>Too many requests</h1><p>Please wait a moment and try again.</p>",
            {**rate_headers, "RateLimit-Remaining": "0",
             "Retry-After": str(max(1, limit.retry_after))},
        )

    # 2. Find the link: Redis cache first, then Postgres (unique index on code).
    row = link_cache.get_cached(code) if code else None
    if row is None and code:
        try:
            row = db.execute(
                text("SELECT * FROM public.lookup_public_link(:code)"),
                {"code": code},
            ).mappings().first()
        except (OperationalError, InterfaceError, DBAPIError) as exc:
            # Postgres is unreachable: fall back to the last-known copy so cached links keep redirecting
            logger.warning("link lookup failed (%s); trying the last-known copy of %s", type(exc).__name__, code)
            row = link_cache.get_stale(code)
            if row is None:
                return _page(
                    503,
                    "Temporarily unavailable",
                    "<h1>We can't open this link right now</h1><p>Snip is having trouble. Please try again in a minute.</p>"
                    "<small>HTTP 503</small>",
                    {**rate_headers, "Retry-After": "30"},
                )
        else:
            if row:
                link_cache.put_cached(code, row)

    if not row:
        return _page(
            404,
            "Not found",
            "<h1>This link doesn't exist</h1>"
            f"<p><span class='code'>snip.to/{escape(code)}</span> isn't a Snip link. "
            "Check the spelling - short links are easy to mistype.</p>"
            "<small>HTTP 404</small>",
            rate_headers,
        )

    if row["deleted_at"] is not None:
        return _page(
            410,
            "Removed",
            "<h1>This link was turned off</h1>"
            f"<p>The owner of <span class='code'>snip.to/{escape(code)}</span> moved it to Trash. "
            "It may come back if they restore it within 30 days.</p>"
            "<small>HTTP 410 Gone</small>",
            rate_headers,
        )

    destination = row["destination_url"]

    # "+" preview page: see where a short link goes before opening it.
    if is_preview:
        safe = escape(destination, quote=True)
        return _page(
            200,
            "Link preview",
            f"<h1>snip.to/{escape(code)}+</h1><p>See where this short link goes before you open it.</p>"
            f"<p><strong>Goes to</strong><br>{safe}</p>"
            f"<p>Created by {escape(row['company_name'])} &middot; @{escape(row['email_domain'])}</p>"
            f"<a class='btn' href='{safe}' rel='noopener noreferrer'>Continue to "
            f"{escape(urlsplit(destination).hostname or '')}</a>",
            rate_headers,
        )

    # 3. Publish the click (RabbitMQ, not Postgres) - GET only, humans only.
    is_bot = bool(_BOT_UA.search(request.headers.get("user-agent", "")))
    if request.method == "GET" and not is_bot:
        _publish_click(request, row)

    # 4. 302, never 301: browsers cache a 301 forever (FRR2).
    return RedirectResponse(
        url=destination,
        status_code=status.HTTP_302_FOUND,
        headers={"Cache-Control": "private, max-age=90", **rate_headers},
    )
