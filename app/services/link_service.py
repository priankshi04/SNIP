import re
import secrets
import string

from urllib.parse import urlsplit

from fastapi import HTTPException, status
from sqlalchemy import func, or_, text
from sqlalchemy.orm import Session, aliased
from sqlalchemy.exc import IntegrityError
from datetime import datetime, timezone, timedelta

from app.models.link_share import LinkShare
from app.models.link import Link
from app.models.click import Click
from app.core.config import settings
from app.messaging.events import record_event
from app.messaging.outbox import add_event
from app.services import link_activity, link_cache
from app.models.workspace import Workspace
from app.models.workspace_member import WorkspaceMember
from app.models.user import User


BASE62_CHARACTERS = string.ascii_letters + string.digits


TRASH_RETENTION_DAYS = 30
MAX_TAGS = 10
_TAG_RE = re.compile(r"^[a-z0-9][a-z0-9 _-]{0,29}$")


def clean_title(title: str | None) -> str | None:
    title = (title or "").strip()
    if not title:
        return None
    if len(title) > 200:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The title can be at most 200 characters."
        )
    return title


def clean_tags(tags: list[str] | None) -> list[str]:
    """Lower-case, de-duplicated tags (FRL1); at most 10, 30 characters each."""
    result: list[str] = []
    for raw in tags or []:
        tag = (raw or "").strip().lower()
        if not tag:
            continue
        if not _TAG_RE.match(tag):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Tags use letters, numbers, spaces, hyphens or underscores (30 characters max)."
            )
        if tag not in result:
            result.append(tag)
    if len(result) > MAX_TAGS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"A link can have at most {MAX_TAGS} tags."
        )
    return result


def generate_short_code(length: int = 7) -> str:
    """Generate a random Base62 short code."""
    return "".join(
        secrets.choice(BASE62_CHARACTERS)
        for _ in range(length)
    )


def validate_destination_url(destination_url: str) -> None:
    """Allow only valid HTTP and HTTPS destination URLs."""

    if len(destination_url) > 2048:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Destination URL cannot exceed 2048 characters."
        )

    try:
        parsed_url = urlsplit(destination_url)

        if (
            parsed_url.scheme.lower() not in ("http", "https")
            or not parsed_url.hostname
        ):
            raise ValueError

        # Validate the port if one is provided.
        _ = parsed_url.port

    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please provide a valid HTTP or HTTPS URL."
        )


RESERVED_ALIASES = {
    "admin", "api", "login", "logout", "signin", "signup", "register", "auth",
    "oauth", "google", "health", "docs", "redoc", "openapi", "static", "assets",
    "workspaces", "workspace", "links", "link", "people", "trash", "settings",
    "invitations", "invitation", "invite", "accept", "reset", "verify", "forgot",
    "password", "snip", "www", "app", "help", "about", "terms", "privacy",
    "support", "dashboard", "account", "users", "user", "me", "qr", "stats",
}

_ALIAS_RE = re.compile(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*")


def validate_custom_alias(
    alias: str,
    current_user: User
) -> None:
    """
    FRL2: letters, numbers and hyphens; 4-40 characters for Members; 3 or fewer
    is Coordinator-only (Coordinators may use 1-40). Reserved words refused.
    """

    if not alias:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Custom alias cannot be empty."
        )

    if not _ALIAS_RE.fullmatch(alias):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Custom alias can contain only letters, numbers and single hyphens."
        )

    if alias.lower() in RESERVED_ALIASES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This alias is reserved. Please choose another."
        )

    if current_user.role == "COORDINATOR":
        if not 1 <= len(alias) <= 40:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Aliases must contain 1 to 40 characters."
            )

    elif current_user.role == "MEMBER":
        if len(alias) <= 3:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Aliases of 3 characters or fewer are for Coordinators only."
            )
        if len(alias) > 40:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Member aliases must contain 4 to 40 characters."
            )

    else:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your role cannot create custom aliases."
        )


def check_workspace_access(db: Session,current_user: User,workspace_id) -> Workspace:

    workspace = db.query(Workspace).filter(Workspace.id == workspace_id,Workspace.tenant_id == current_user.tenant_id).first()

    if not workspace:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,detail="Workspace not found.")

    if workspace.archived_at is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,detail="Cannot create links in an archived workspace.")

    if current_user.role == "COORDINATOR":

        if workspace.created_by != current_user.id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,detail="You can create links only in workspaces created by you.")

    elif current_user.role == "MEMBER":

        membership = db.query(WorkspaceMember).filter(WorkspaceMember.workspace_id == workspace.id,WorkspaceMember.user_id == current_user.id,
            WorkspaceMember.tenant_id == current_user.tenant_id
        ).first()

        if not membership:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,detail="You are not assigned to this workspace.")

    else:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,detail="Your role cannot create links.")
    return workspace



def create_link(db: Session,current_user: User,workspace_id,destination_url: str,custom_alias: str | None = None,title: str | None = None,tags: list[str] | None = None) -> Link:

    # 1. Validate destination URL.
    validate_destination_url(destination_url)

    # 2. Verify workspace access.
    check_workspace_access(
        db=db,
        current_user=current_user,
        workspace_id=workspace_id
    )

    # 3. Generate or validate short code.
    if custom_alias:
        short_code = custom_alias.strip()
        validate_custom_alias(short_code, current_user)
        is_custom_alias = True

    else:
        short_code = generate_short_code()
        is_custom_alias = False

    # 4. Check whether the short code already exists.
    existing_link = db.query(Link).filter(
        Link.short_code == short_code
    ).first()

    if existing_link:
        if is_custom_alias:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This custom alias is already taken."
            )

        # Regenerate if a randomly generated code already exists.
        for _ in range(5):
            short_code = generate_short_code()

            existing_link = db.query(Link).filter(
                Link.short_code == short_code
            ).first()

            if not existing_link:
                break

        else:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Unable to generate a unique short code. Try again."
            )

    # 5. Create the link.
    link = Link(
        tenant_id=current_user.tenant_id,
        workspace_id=workspace_id,
        created_by=current_user.id,
        destination_url=destination_url,
        short_code=short_code,
        is_custom_alias=is_custom_alias,
        title=clean_title(title),
        tags=clean_tags(tags)
    )

    try:
        db.add(link)
        db.flush()
        link_activity.record(db, current_user, link.id, "created", {"short_code": link.short_code})
        db.commit()
        db.refresh(link)

    except IntegrityError:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The short code is already in use. Try again."
        )

    link_cache.write_through(db, link)
    return link


def check_workspace_view_access(
    db: Session,
    current_user: User,
    workspace_id
) -> Workspace:

    workspace = db.query(Workspace).filter(
        Workspace.id == workspace_id,
        Workspace.tenant_id == current_user.tenant_id
    ).first()

    if not workspace:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workspace not found."
        )

    if current_user.role == "COORDINATOR":
        # Coordinators can view all company workspaces.
        return workspace

    if current_user.role in ("MEMBER", "VIEWER"):
        membership = db.query(WorkspaceMember).filter(
            WorkspaceMember.workspace_id == workspace.id,
            WorkspaceMember.user_id == current_user.id,
            WorkspaceMember.tenant_id == current_user.tenant_id
        ).first()

        if not membership:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You are not assigned to this workspace."
            )

        return workspace

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Your role cannot access workspace links."
    )


def get_workspace_links(
    db: Session,
    current_user: User,
    workspace_id,
    q: str | None = None,
    owner_id=None,
    tag: str | None = None,
    sort: str = "newest",
    limit: int = 1000,
    offset: int = 0,
    owner_disabled: bool = False,
):
    """FRL4: search, filter by owner / tag, sort by clicks or date."""
    check_workspace_view_access(
        db,
        current_user,
        workspace_id
    )

    counts = (
        db.query(Click.link_id.label("link_id"), func.count().label("n"))
        .filter(Click.is_bot.is_(False))
        .group_by(Click.link_id)
        .subquery()
    )

    query = (
        db.query(Link, func.coalesce(counts.c.n, 0).label("click_count"))
        .outerjoin(counts, counts.c.link_id == Link.id)
        .filter(
            Link.tenant_id == current_user.tenant_id,
            Link.workspace_id == workspace_id,
            Link.deleted_at.is_(None)
        )
    )

    if q and q.strip():
        like = f"%{q.strip().lower()}%"
        query = query.filter(or_(
            func.lower(Link.short_code).like(like),
            func.lower(Link.destination_url).like(like),
            func.lower(func.coalesce(Link.title, "")).like(like),
        ))
    if owner_id:
        query = query.filter(Link.created_by == owner_id)
    if tag and tag.strip():
        query = query.filter(Link.tags.contains([tag.strip().lower()]))
    if owner_disabled:
        query = query.filter(Link.created_by.in_(
            db.query(User.id).filter(User.tenant_id == current_user.tenant_id, User.status == "DISABLED")
        ))

    if sort == "clicks":
        query = query.order_by(func.coalesce(counts.c.n, 0).desc(), Link.created_at.desc())
    elif sort == "oldest":
        query = query.order_by(Link.created_at.asc())
    else:
        query = query.order_by(Link.created_at.desc())

    links = []
    for link, n in query.offset(offset).limit(limit).all():
        link.click_count = int(n)
        links.append(link)
    return links


def get_link_by_id(
    db: Session,
    current_user: User,
    link_id,
    include_deleted: bool = False
) -> Link:

    # 1. Find the link within the current tenant.
    query = db.query(Link).filter(
        Link.id == link_id,
        Link.tenant_id == current_user.tenant_id
    )
    if not include_deleted:
        query = query.filter(Link.deleted_at.is_(None))
    link = query.first()

    if not link:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Link not found."
        )

    # 2. Coordinators retain their existing access.
    if current_user.role == "COORDINATOR":
        check_workspace_view_access(
            db,
            current_user,
            link.workspace_id
        )
        return link

    # 3. Members retain their workspace-membership access.
    if current_user.role == "MEMBER":
        check_workspace_view_access(
            db,
            current_user,
            link.workspace_id
        )
        return link

    # 4. Viewers can access a link through workspace membership.
    if current_user.role == "VIEWER":

        if current_user.status != "ACTIVE":
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Link not found."
            )

        membership = db.query(WorkspaceMember).filter(
            WorkspaceMember.workspace_id == link.workspace_id,
            WorkspaceMember.user_id == current_user.id,
            WorkspaceMember.tenant_id == current_user.tenant_id
        ).first()

        if membership:
            return link

        # 5. Otherwise, check individual link sharing.
        if has_active_link_share(
            db,
            current_user,
            link.id
        ):
            return link

        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Link not found."
        )

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Your role cannot access links."
    )

def authorise_link_management(db: Session, current_user: User, link: Link) -> None:
    """
    Who may edit / delete / restore a link (PRD permission matrix):
    a Coordinator for links in their workspaces, a Member for their own links.
    Raises 403 otherwise. The database policies enforce the same rule again.
    """
    if current_user.role == "COORDINATOR":
        workspace = db.query(Workspace).filter(
            Workspace.id == link.workspace_id,
            Workspace.tenant_id == current_user.tenant_id,
            Workspace.created_by == current_user.id
        ).first()

        if not workspace:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You can change links only in your own workspaces."
            )

    elif current_user.role == "MEMBER":
        if link.created_by != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You can change only your own links."
            )

        membership = db.query(WorkspaceMember).filter(
            WorkspaceMember.workspace_id == link.workspace_id,
            WorkspaceMember.user_id == current_user.id,
            WorkspaceMember.tenant_id == current_user.tenant_id
        ).first()

        if not membership:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You are not assigned to this workspace."
            )

    else:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your role cannot change links."
        )


def _load_link_for_change(db: Session, current_user: User, link_id, deleted: bool) -> Link:
    # Read WITHOUT a row lock first: RLS hides rows the caller cannot UPDATE
    # from SELECT ... FOR UPDATE, which would turn "not yours" (403) into 404.
    query = db.query(Link).filter(
        Link.id == link_id,
        Link.tenant_id == current_user.tenant_id,
    )
    query = query.filter(Link.deleted_at.isnot(None) if deleted else Link.deleted_at.is_(None))
    link = query.first()

    if not link:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Link not found."
        )
    return link


def _link_event(link: Link, actor: User, changes: list[str] | None = None) -> dict:
    """Payload of link.updated / link.deleted: self-contained, so listeners need no database lookups."""
    return {"link_id": str(link.id), "short_code": link.short_code, "owner_id": str(link.created_by),
            "actor_id": str(actor.id), "actor_name": actor.full_name, "changes": changes or []}


def update_link(
    db: Session,
    current_user: User,
    link_id,
    destination_url: str | None = None,
    title: str | None = None,
    tags: list[str] | None = None,
    fields: set[str] | None = None
) -> Link:
    """
    FRL3: the destination can change at any time, the short code never does.
    Only the fields named in ``fields`` are touched (PATCH semantics).
    """
    fields = fields if fields is not None else {"destination_url"}

    link = _load_link_for_change(db, current_user, link_id, deleted=False)

    if "destination_url" in fields:
        if destination_url is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="The destination cannot be empty."
            )
        validate_destination_url(destination_url)

    new_title = clean_title(title) if "title" in fields else None
    new_tags = clean_tags(tags) if "tags" in fields else None

    authorise_link_management(db, current_user, link)

    # Authorised: lock the row, then update.
    db.refresh(link, with_for_update=True)
    old_destination, old_title, old_tags = link.destination_url, link.title, list(link.tags or [])
    if "destination_url" in fields:
        link.destination_url = destination_url
    if "title" in fields:
        link.title = new_title
    if "tags" in fields:
        link.tags = new_tags

    changes: list[str] = []
    try:
        if "destination_url" in fields and destination_url != old_destination:
            link_activity.record(db, current_user, link.id, "destination_changed",
                                 {"from": old_destination, "to": destination_url})
            changes.append("destination")
        if "title" in fields and new_title != old_title:
            link_activity.record(db, current_user, link.id, "title_changed",
                                 {"from": old_title, "to": new_title})
            changes.append("title")
        if "tags" in fields:
            added = [t for t in (new_tags or []) if t not in old_tags]
            removed = [t for t in old_tags if t not in (new_tags or [])]
            if added:
                link_activity.record(db, current_user, link.id, "tags_added", {"tags": added})
            if removed:
                link_activity.record(db, current_user, link.id, "tags_removed", {"tags": removed})
            if added or removed:
                changes.append("tags")
        if changes:
            record_event(db, "link.updated", current_user.tenant_id, _link_event(link, current_user, changes))
        db.commit()
        db.refresh(link)

    except Exception:
        db.rollback()
        raise

    link_cache.write_through(db, link)
    return link


def delete_link(db: Session, current_user: User, link_id) -> Link:
    """FRL5: delete = move to Trash. The link answers 410 from the next request."""
    link = _load_link_for_change(db, current_user, link_id, deleted=False)
    authorise_link_management(db, current_user, link)

    db.refresh(link, with_for_update=True)
    link.deleted_at = datetime.now(timezone.utc)
    link_activity.record(db, current_user, link.id, "deleted")
    record_event(db, "link.deleted", current_user.tenant_id, _link_event(link, current_user))
    # FR-DJ1: a delayed message that wakes when the link has spent its 30 days in Trash. It carries the exact
    # deleted_at, so a link restored in the meantime (or restored and deleted again) is not erased by it.
    add_event(db, "trash.delay", current_user.tenant_id, {
        "due_at": (link.deleted_at + timedelta(days=TRASH_RETENTION_DAYS)).timestamp(),
        "event": {"link_id": str(link.id), "short_code": link.short_code,
                  "deleted_at": link.deleted_at.isoformat()},
    })
    db.commit()
    db.refresh(link)
    link_cache.write_through(db, link)
    return link


def restore_link(db: Session, current_user: User, link_id) -> Link:
    """Restore from Trash within 30 days (Coordinator: any; Member: own links)."""
    link = _load_link_for_change(db, current_user, link_id, deleted=True)
    authorise_link_management(db, current_user, link)

    cutoff = datetime.now(timezone.utc) - timedelta(days=TRASH_RETENTION_DAYS)
    if link.deleted_at < cutoff:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="This link has been in Trash for more than 30 days and can no longer be restored."
        )

    db.refresh(link, with_for_update=True)
    link.deleted_at = None
    link_activity.record(db, current_user, link.id, "restored")
    db.commit()
    db.refresh(link)
    link_cache.write_through(db, link)
    return link


def list_trash(db: Session, current_user: User, workspace_id):
    """Links in Trash: a Coordinator sees the workspace's, a Member their own."""
    if current_user.role not in ("COORDINATOR", "MEMBER"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your role cannot use Trash."
        )

    check_workspace_view_access(db, current_user, workspace_id)

    cutoff = datetime.now(timezone.utc) - timedelta(days=TRASH_RETENTION_DAYS)
    query = db.query(Link).filter(
        Link.tenant_id == current_user.tenant_id,
        Link.workspace_id == workspace_id,
        Link.deleted_at.isnot(None),
        Link.deleted_at >= cutoff
    )
    if current_user.role == "MEMBER":
        query = query.filter(Link.created_by == current_user.id)

    links = query.order_by(Link.deleted_at.desc()).all()
    for link in links:
        link.purge_at = link.deleted_at + timedelta(days=TRASH_RETENTION_DAYS)
    return links


def purge_expired_trash() -> int:
    """Clean-up job: erase links that spent more than 30 days in Trash."""
    from app.database.connection import SessionLocal

    session = SessionLocal()
    try:
        removed = session.execute(
            text("SELECT public.purge_trashed_links(:days)"),
            {"days": TRASH_RETENTION_DAYS}
        ).scalar_one()
        session.commit()
        return int(removed or 0)
    finally:
        session.close()


# --------------------------------------------------------------------------- #
# click statistics (FRL6, FRS, "export CSV")
# --------------------------------------------------------------------------- #

def get_link_stats(db: Session, current_user: User, link_id, days: int = 30) -> dict:
    """
    Anyone who can read the link can read its stats (PRD matrix). Bots are
    excluded. Visits are read through RLS, so a Viewer with a single-link
    share sees that link only.
    """
    link = get_link_by_id(db, current_user, link_id)
    days = max(1, min(int(days), 365))
    since = datetime.now(timezone.utc) - timedelta(days=days)

    human = [Click.link_id == link.id, Click.is_bot.is_(False)]

    total = db.query(func.count()).select_from(Click).filter(*human).scalar() or 0
    in_range = db.query(func.count()).select_from(Click).filter(
        *human, Click.clicked_at >= since
    ).scalar() or 0
    unique = db.query(func.count(func.distinct(Click.ip_hash))).filter(
        *human, Click.clicked_at >= since
    ).scalar() or 0

    day = func.date_trunc("day", Click.clicked_at)
    by_day = {
        d.date().isoformat(): n
        for d, n in db.query(day, func.count()).filter(
            *human, Click.clicked_at >= since
        ).group_by(day).all()
    }
    series = []
    for i in range(days - 1, -1, -1):
        d = (datetime.now(timezone.utc) - timedelta(days=i)).date().isoformat()
        series.append({"date": d, "clicks": by_day.get(d, 0)})

    def top(column, n=8):
        rows = db.query(column, func.count().label("n")).filter(
            *human, Click.clicked_at >= since
        ).group_by(column).order_by(text("n DESC")).limit(n).all()
        return [{"name": name or "Direct / unknown", "clicks": count} for name, count in rows]

    return {
        "link_id": link.id,
        "days": days,
        "total_clicks": total,
        "clicks_in_range": in_range,
        "unique_visitors": unique,
        "by_day": series,
        "top_referrers": top(Click.referrer),
        "devices": top(Click.device),
        "countries": [],  # not collected: only a hashed IP is stored (privacy NFR)
    }


def export_link_clicks_csv(db: Session, current_user: User, link_id) -> tuple[str, str]:
    """CSV of the clicks the caller may see: time, referrer, device, visitor."""
    import csv
    import io

    link = get_link_by_id(db, current_user, link_id)
    rows = (
        db.query(Click.clicked_at, Click.referrer, Click.device, Click.ip_hash)
        .filter(Click.link_id == link.id, Click.is_bot.is_(False))
        .order_by(Click.clicked_at.desc())
        .limit(100000)
        .all()
    )

    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["clicked_at_utc", "referrer", "device", "visitor_id"])
    for at, referrer, device, ip_hash in rows:
        # Spreadsheet formula injection guard on text we did not write.
        safe = lambda v: ("'" + v) if v and v[0] in "=+-@\t\r" else (v or "")
        writer.writerow([at.isoformat(), safe(referrer), safe(device), (ip_hash or "")[:12]])

    return f"snip-{link.short_code}-clicks.csv", out.getvalue()


def _is_public_host(host: str | None) -> bool:
    import ipaddress
    import socket

    if not host:
        return False
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    for info in infos:
        addr = ipaddress.ip_address(info[4][0])
        if (addr.is_private or addr.is_loopback or addr.is_link_local
                or addr.is_reserved or addr.is_multicast or addr.is_unspecified):
            return False
    return True


def trace_redirect(db: Session, current_user: User, link_id) -> dict:
    """
    FRQ4 "Test the redirect": shows what a visitor request would do without
    counting a click and without bumping the rate-limit counter.
    """
    from app.core.config import settings
    from app.services.rate_limit_service import peek_hits

    link = get_link_by_id(db, current_user, link_id)

    hits = peek_hits(f"code:{link.short_code}", 60)

    destination_status = {"checked": False}
    try:
        import httpx

        if not _is_public_host(urlsplit(link.destination_url).hostname):
            # SSRF guard: never probe loopback / private / link-local addresses.
            raise PermissionError("private address")

        resp = httpx.head(
            link.destination_url,
            follow_redirects=False,
            timeout=3.0,
            headers={"User-Agent": "SnipRedirectTest/1.0"}
        )
        destination_status = {
            "checked": True,
            "status_code": resp.status_code,
            "ok": resp.status_code < 400 or resp.status_code in (401, 403, 405),
        }
    except Exception as exc:
        destination_status = {"checked": True, "ok": False, "error": type(exc).__name__}

    short_url = f"{settings.SNIP_BASE_URL.rstrip('/')}/{link.short_code}"

    return {
        "short_url": short_url,
        "steps": [
            {
                "name": "Rate limit",
                "ok": hits <= settings.RATE_LIMIT_REDIRECT_PER_CODE_PER_MIN,
                "detail": f"{hits} of {settings.RATE_LIMIT_REDIRECT_PER_CODE_PER_MIN} requests this minute for this code "
                          f"(per visitor: {settings.RATE_LIMIT_REDIRECT_PER_IP_PER_MIN}/min)",
            },
            {
                "name": "Link found",
                "ok": link.deleted_at is None,
                "detail": "Found" if link.deleted_at is None else "In Trash - visitors get 410 Gone",
            },
            {
                "name": "Response",
                "ok": link.deleted_at is None,
                "detail": f"302 Found -> {link.destination_url}" if link.deleted_at is None else "410 Gone",
            },
            {
                "name": "Destination",
                "ok": bool(destination_status.get("ok")),
                "detail": (
                    f"Responded {destination_status['status_code']}"
                    if destination_status.get("status_code")
                    else f"Could not reach it ({destination_status.get('error', 'unknown')})"
                ),
            },
        ],
        "counted_as_click": False,
    }


def check_link_share_permission(
    db: Session,
    current_user: User,
    link: Link
) -> None:

    if current_user.role == "MEMBER":

        if link.created_by != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You can share only your own links."
            )

        membership = db.query(WorkspaceMember).filter(
            WorkspaceMember.workspace_id == link.workspace_id,
            WorkspaceMember.user_id == current_user.id,
            WorkspaceMember.tenant_id == current_user.tenant_id
        ).first()

        if not membership:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You are not assigned to this workspace."
            )

    elif current_user.role == "COORDINATOR":

        workspace = db.query(Workspace).filter(
            Workspace.id == link.workspace_id,
            Workspace.tenant_id == current_user.tenant_id,
            Workspace.created_by == current_user.id
        ).first()

        if not workspace:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You can share links only in your own workspaces."
            )

    else:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your role cannot share links."
        )

def create_link_share(
    db: Session,
    current_user: User,
    link_id,
    recipient_user_id,
    expires_at: datetime | None = None
) -> LinkShare:

    # 0. Only Members and Coordinators can share; decide this before looking
    #    the link up (RLS hides links a Viewer has no access to -> 404).
    if current_user.role not in ("MEMBER", "COORDINATOR"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your role cannot share links."
        )

    # 1. Find the link in the current tenant.
    link = db.query(Link).filter(
        Link.id == link_id,
        Link.tenant_id == current_user.tenant_id,
        Link.deleted_at.is_(None)
    ).first()

    if not link:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Link not found."
        )

    # 2. Check whether the current user can share this link.
    check_link_share_permission(
        db,
        current_user,
        link
    )

    # 3. Find the recipient in the same tenant.
    recipient = db.query(User).filter(
        User.id == recipient_user_id,
        User.tenant_id == current_user.tenant_id
    ).first()

    if not recipient:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Recipient not found."
        )

    # 4. Only active Viewers can receive individual link shares.
    if recipient.role != "VIEWER":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Links can only be shared with Viewers."
        )

    if recipient.status != "ACTIVE":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The Viewer must accept the invitation and activate their account before receiving a link share."
        )

    # 5. Set the default expiration to 30 days.
    now = datetime.now(timezone.utc)

    if expires_at is None:
        expires_at = now + timedelta(days=30)

    if expires_at.tzinfo is None or expires_at.utcoffset() is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Expiration date must include timezone information."
        )

    if expires_at <= now:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Expiration date must be in the future."
        )

    # 6. Prevent duplicate active or existing share records.
    existing_share = db.query(LinkShare).filter(
        LinkShare.link_id == link.id,
        LinkShare.user_id == recipient.id,
        LinkShare.tenant_id == current_user.tenant_id
    ).first()

    if existing_share:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This link has already been shared with this Viewer."
        )

    # 7. Create the share.
    link_share = LinkShare(
        link_id=link.id,
        user_id=recipient.id,
        shared_by=current_user.id,
        tenant_id=current_user.tenant_id,
        expires_at=expires_at
    )

    try:
        db.add(link_share)
        db.flush()                                            # the share's id is needed for the delayed notice below
        link_activity.record(db, current_user, link.id, "shared",
                             {"with": recipient.full_name, "email": recipient.email,
                              "expires_at": expires_at})
        record_event(db, "link.shared", current_user.tenant_id, {
            "link_id": str(link.id), "short_code": link.short_code, "title": link.title,
            "shared_with_user_id": str(recipient.id), "shared_with_email": recipient.email,
            "shared_with_name": recipient.full_name,
            "shared_by_id": str(current_user.id), "shared_by_name": current_user.full_name,
            "ends_at": expires_at.isoformat(),
            "open_url": f"{settings.FRONTEND_URL.rstrip('/')}/shared",
        })
        # FR-DJ2: a delayed message that wakes one day before the end date. A share that already ends within a day
        # gets none: the person was just told the end date, and "ends tomorrow" would arrive with the share itself.
        due_at = expires_at.timestamp() - settings.SHARE_NOTICE_BEFORE_SECONDS
        if due_at > now.timestamp():
            add_event(db, "share.delay", current_user.tenant_id, {"due_at": due_at, "event": {
                "share_id": str(link_share.id), "link_id": str(link.id), "short_code": link.short_code,
                "title": link.title, "viewer_id": str(recipient.id), "viewer_name": recipient.full_name,
                "sharer_id": str(current_user.id), "sharer_name": current_user.full_name,
                "ends_at": expires_at.isoformat(),
            }})
        db.commit()
        db.refresh(link_share)

    except IntegrityError:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Unable to create the link share. It may already exist."
        )

    return link_share

def has_active_link_share(
    db: Session,
    current_user: User,
    link_id
) -> bool:

    if current_user.role != "VIEWER":
        return False

    if current_user.status != "ACTIVE":
        return False

    now = datetime.now(timezone.utc)

    share = db.query(LinkShare).filter(
        LinkShare.link_id == link_id,
        LinkShare.user_id == current_user.id,
        LinkShare.tenant_id == current_user.tenant_id,
        LinkShare.expires_at > now
    ).first()

    return share is not None

def remove_link_share(
    db: Session,
    current_user: User,
    link_id,
    recipient_user_id
) -> None:

    # 0. Only Members and Coordinators can share; decide this before looking
    #    the link up (RLS hides links a Viewer has no access to -> 404).
    if current_user.role not in ("MEMBER", "COORDINATOR"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your role cannot share links."
        )

    # 1. Find the link in the current tenant.
    link = db.query(Link).filter(
        Link.id == link_id,
        Link.tenant_id == current_user.tenant_id
    ).first()

    if not link:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Link not found."
        )

    # 2. Verify that the current user is allowed to manage sharing.
    check_link_share_permission(
        db,
        current_user,
        link
    )

    # 3. Find the share. The link owner and the workspace Coordinator may each
    #    remove any share on the link (check_link_share_permission above; RLS
    #    backs this up), not only the ones they created themselves.
    share = db.query(LinkShare).filter(
        LinkShare.link_id == link.id,
        LinkShare.user_id == recipient_user_id,
        LinkShare.tenant_id == current_user.tenant_id
    ).first()

    if not share:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Link share not found."
        )

    # 4. Remove the share.
    try:
        removed = db.query(User).filter(User.id == recipient_user_id).first()
        db.delete(share)
        link_activity.record(db, current_user, link.id, "share_removed",
                             {"with": removed.full_name if removed else None})
        db.commit()

    except Exception:
        db.rollback()
        raise


# --------------------------------------------------------------------------- #
# Sharing helpers used by the UI (no UUIDs to paste)
# --------------------------------------------------------------------------- #

def list_shared_with_me(db: Session, current_user: User) -> list[dict]:
    """
    FRS5: the Viewer's "Shared with me" page - every unexpired single-link share
    with who shared it and when it ends. Computed against ``now()`` so expired
    shares disappear without a background job (FRS3).
    """
    if current_user.role != "VIEWER" or current_user.status != "ACTIVE":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only active Viewers have single-link shares."
        )

    now = datetime.now(timezone.utc)
    sharer = aliased(User)

    rows = (
        db.query(LinkShare, Link, sharer)
        .join(Link, (Link.id == LinkShare.link_id) & (Link.tenant_id == LinkShare.tenant_id))
        .join(sharer, sharer.id == LinkShare.shared_by)
        .filter(
            LinkShare.user_id == current_user.id,
            LinkShare.tenant_id == current_user.tenant_id,
            LinkShare.expires_at > now,
            Link.deleted_at.is_(None)
        )
        .order_by(LinkShare.created_at.desc())
        .all()
    )

    result = []
    for share, link, by in rows:
        # The workspace row itself is hidden from this Viewer by RLS; a narrow
        # SECURITY DEFINER function returns just its name for a live share.
        workspace_name = db.execute(
            text("SELECT public.shared_workspace_name(:link_id)"),
            {"link_id": link.id}
        ).scalar()

        result.append({
            "share_id": share.id,
            "link": link,
            "workspace_name": workspace_name,
            "shared_by_name": by.full_name,
            "shared_at": share.created_at,
            "expires_at": share.expires_at,
        })

    return result


def list_link_shares(db: Session, current_user: User, link_id) -> list[dict]:
    """Option-B shares on one link ("Who can see this link")."""
    link = get_link_by_id(db, current_user, link_id)
    now = datetime.now(timezone.utc)
    sharer = aliased(User)
    viewer = aliased(User)

    rows = (
        db.query(LinkShare, viewer, sharer)
        .join(viewer, viewer.id == LinkShare.user_id)
        .join(sharer, sharer.id == LinkShare.shared_by)
        .filter(
            LinkShare.link_id == link.id,
            LinkShare.tenant_id == current_user.tenant_id,
            LinkShare.expires_at > now
        )
        .order_by(LinkShare.created_at.desc())
        .all()
    )

    return [
        {
            "share_id": share.id,
            "user_id": v.id,
            "full_name": v.full_name,
            "email": v.email,
            "shared_by_name": by.full_name,
            "shared_by": by.id,
            "expires_at": share.expires_at,
            "created_at": share.created_at,
        }
        for share, v, by in rows
    ]


def search_share_candidates(
    db: Session,
    current_user: User,
    link_id,
    search: str,
    limit: int = 20
) -> list[dict]:
    """
    FRS2 share picker. Lists Viewers by name or e-mail. Active Viewers are
    selectable; invited-but-not-accepted and disabled Viewers are returned
    greyed out with the reason; Members are listed with a hint to add them to
    the workspace instead.
    """
    link = db.query(Link).filter(
        Link.id == link_id,
        Link.tenant_id == current_user.tenant_id,
        Link.deleted_at.is_(None)
    ).first()

    if not link:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Link not found."
        )

    check_link_share_permission(db, current_user, link)

    term = f"%{search.strip()}%"
    now = datetime.now(timezone.utc)

    query = db.query(User).filter(User.tenant_id == current_user.tenant_id,User.role.in_(("VIEWER", "MEMBER")))

    if search.strip():
        query = query.filter(or_(User.full_name.ilike(term), User.email.ilike(term)))

    users = query.order_by(User.role.desc(), User.full_name.asc()).limit(max(1, min(limit, 50))).all()

    shared_ids = {
        row[0] for row in db.query(LinkShare.user_id).filter(
            LinkShare.link_id == link.id,
            LinkShare.tenant_id == current_user.tenant_id,
            LinkShare.expires_at > now
        ).all()
    }

    result = []
    for u in users:
        eligible = False
        reason = None

        if u.role == "MEMBER":
            reason = "Member - add to the workspace instead"
        elif u.status == "DISABLED":
            reason = "Disabled"
        elif u.status != "ACTIVE":
            reason = "Invite not accepted yet"
        elif u.id in shared_ids:
            reason = "Already shared with this link"
        else:
            eligible = True

        result.append({
            "user_id": u.id,
            "full_name": u.full_name,
            "email": u.email,
            "role": u.role,
            "status": u.status,
            "eligible": eligible,
            "reason": reason,
        })

    return result



def with_owner_names(db: Session, links):
    """
    Decorate link(s) with ``owner_name`` so the UI shows people, not UUIDs.
    Accepts one Link or a list; returns the same shape.
    """
    single = isinstance(links, Link)
    items = [links] if single else list(links)

    ids = {l.created_by for l in items}
    names = {}
    disabled = set()
    if ids:
        for uid, name, user_status in db.query(User.id, User.full_name, User.status).filter(User.id.in_(ids)).all():
            names[uid] = name
            if user_status == "DISABLED":
                disabled.add(uid)

    missing = [l.id for l in items if not hasattr(l, "click_count")]
    counts = {}
    if missing:
        counts = dict(
            db.query(Click.link_id, func.count())
            .filter(Click.link_id.in_(missing), Click.is_bot.is_(False))
            .group_by(Click.link_id)
            .all()
        )

    for l in items:
        l.owner_name = names.get(l.created_by)
        l.owner_disabled = l.created_by in disabled
        if not hasattr(l, "click_count"):
            l.click_count = int(counts.get(l.id, 0))

    return items[0] if single else items
