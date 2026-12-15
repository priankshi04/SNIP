import secrets
import string

from urllib.parse import urlsplit

from fastapi import HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from datetime import datetime, timezone, timedelta

from app.models.link_share import LinkShare
from app.models.link import Link
from app.models.workspace import Workspace
from app.models.workspace_member import WorkspaceMember
from app.models.user import User


BASE62_CHARACTERS = string.ascii_letters + string.digits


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


def validate_custom_alias(
    alias: str,
    current_user: User
) -> None:
    """Validate custom aliases according to company role."""

    if not alias:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Custom alias cannot be empty."
        )

    if not alias.isalnum():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Custom alias can contain only letters and numbers."
        )

    if current_user.role == "COORDINATOR":
        if len(alias) > 3:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Coordinator aliases cannot exceed 3 characters."
            )

    elif current_user.role == "MEMBER":
        if not 4 <= len(alias) <= 40:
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



def create_link(db: Session,current_user: User,workspace_id,destination_url: str,custom_alias: str | None = None) -> Link:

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
        is_custom_alias=is_custom_alias
    )

    try:
        db.add(link)
        db.commit()
        db.refresh(link)

    except IntegrityError:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The short code is already in use. Try again."
        )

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
    workspace_id
):
    check_workspace_view_access(
        db,
        current_user,
        workspace_id
    )

    return db.query(Link).filter(
        Link.tenant_id == current_user.tenant_id,
        Link.workspace_id == workspace_id,
        Link.deleted_at.is_(None)
    ).order_by(Link.created_at.desc()).all()


def get_link_by_id(
    db: Session,
    current_user: User,
    link_id
) -> Link:

    # 1. Find the link within the current tenant.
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

def update_link(
    db: Session,
    current_user: User,
    link_id,
    destination_url: str
) -> Link:

    # 1. Find the link within the authenticated user's tenant.
    link = db.query(Link).filter(
        Link.id == link_id,
        Link.tenant_id == current_user.tenant_id,
        Link.deleted_at.is_(None)
    ).with_for_update().first()

    if not link:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Link not found."
        )

    # 2. Validate the new destination.
    validate_destination_url(destination_url)

    # 3. Apply role-based authorization.
    if current_user.role == "COORDINATOR":

        # Coordinators can edit links in workspaces they created.
        workspace = db.query(Workspace).filter(
            Workspace.id == link.workspace_id,
            Workspace.tenant_id == current_user.tenant_id,
            Workspace.created_by == current_user.id
        ).first()

        if not workspace:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You can edit links only in your own workspaces."
            )

    elif current_user.role == "MEMBER":

        # Members can edit only links they created.
        if link.created_by != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You can edit only your own links."
            )

        # The Member must still belong to the link's workspace.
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
            detail="Your role cannot edit links."
        )

    # 4. Update only the destination URL.
    link.destination_url = destination_url

    try:
        db.commit()
        db.refresh(link)

    except Exception:
        db.rollback()
        raise

    return link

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

    # 3. Find the share created by the current user.
    share = db.query(LinkShare).filter(
        LinkShare.link_id == link.id,
        LinkShare.user_id == recipient_user_id,
        LinkShare.tenant_id == current_user.tenant_id,
        LinkShare.shared_by == current_user.id
    ).first()

    if not share:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Link share not found."
        )

    # 4. Remove the share.
    try:
        db.delete(share)
        db.commit()

    except Exception:
        db.rollback()
        raise