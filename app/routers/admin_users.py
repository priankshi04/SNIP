from fastapi import APIRouter, Depends, HTTPException, status

from app.services.invitation_service import (
    attach_invite_info,
    create_invitation,
    regenerate_invitation,
    resend_invitation_for_user,
    revoke_invitation,
    revoke_invitation_for_user
)
from app.services.password_reset_service import revoke_user_sessions, send_reset_link_to_user
from app.schemas.invitation import (
    InvitationCreateRequest,
    InvitationCreateResponse,
    InvitationRegenerateRequest
)

from datetime import datetime, timezone
from uuid import UUID

from fastapi import  Query
from sqlalchemy.orm import Session
from sqlalchemy import or_

from app.database.connection import get_db
from app.core.dependencies import (
    require_admin
)
from app.models.user import User
from app.models.invitation import Invitation
from app.models.audit_log import AuditLog
from app.messaging.events import record_event

from app.schemas.admin_users import (
    AdminUserResponse,
    AdminUserListResponse,
    AdminUserActionResponse,
)

from app.schemas.admin_users import DisableUserRequest, ResendInviteRequest, RevokeInviteRequest
from app.schemas.role_management import (
    RoleUpdateRequest,
    RoleUpdateResponse,
)

router = APIRouter(
    prefix="/admin/users",
    tags=["User Management"]
)
# to invite a user
@router.post(
    "/invite",
    response_model=InvitationCreateResponse,
    status_code=status.HTTP_201_CREATED
)
def invite_user(
    request: InvitationCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin)
):
    return create_invitation(
        db=db,
        current_user=current_user,
        full_name=request.full_name,
        email=str(request.email),
        role=request.role,
        expiry_hours=request.expiry_hours,
        note=request.note
    )

#to regenerate invitation
@router.post(
    "/invitations/{invitation_id}/regenerate",
    response_model=InvitationCreateResponse,
    status_code=status.HTTP_200_OK
)
def regenerate_user_invitation(
    invitation_id: UUID,
    request: InvitationRegenerateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin)
):
    return regenerate_invitation(
        db=db,
        current_user=current_user,
        invitation_id=invitation_id,
        expiry_hours=request.expiry_hours
    )


#to revoke invitation
@router.post(
    "/invitations/{invitation_id}/revoke",
    status_code=status.HTTP_200_OK
)
def revoke_user_invitation(
    invitation_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin)
):

    return revoke_invitation(
        db=db,
        current_user=current_user,
        invitation_id=invitation_id
    )

# to get the list of the workspace users
@router.get("", response_model=AdminUserListResponse)
def list_workspace_users(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    search: str | None = Query(default=None),
    role: str | None = Query(default=None),
    status: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    query = db.query(User).filter(
        User.tenant_id == current_user.tenant_id,

    )

    if search:
        search_term = f"%{search.strip()}%"
        query = query.filter(
            or_(
                User.full_name.ilike(search_term),
                User.email.ilike(search_term),
            )
        )

    if role:
        allowed_roles = ["ADMIN", "COORDINATOR", "MEMBER", "VIEWER"]
        role = role.upper()

        if role not in allowed_roles:
            raise HTTPException(
                status_code=400,
                detail="Invalid role filter",
            )

        query = query.filter(User.role == role)

    if status:
        allowed_statuses = ["PENDING", "ACTIVE", "DISABLED"]
        status = status.upper()

        if status not in allowed_statuses:
            raise HTTPException(
                status_code=400,
                detail="Invalid status filter",
            )

        query = query.filter(User.status == status)

    total = query.count()

    users = (
        query.order_by(User.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "users": attach_invite_info(db, users),
    }

#to get the specific user using ids
@router.get("/{user_id}", response_model=AdminUserResponse)
def get_workspace_user(
    user_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    user = db.query(User).filter(
        User.id == user_id,
        User.tenant_id == current_user.tenant_id,

    ).first()

    if not user:
        raise HTTPException(
            status_code=404,
            detail="User not found in this workspace",
        )

    return attach_invite_info(db, [user])[0]

# to disable the user using id
@router.patch(
    "/{user_id}/disable",
    response_model=AdminUserActionResponse,
)
def disable_workspace_user(
    user_id: UUID,
    request: DisableUserRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    user = db.query(User).filter(
        User.id == user_id,
        User.tenant_id == current_user.tenant_id,

    ).first()

    if not user:
        raise HTTPException(
            status_code=404,
            detail="User not found in this workspace",
        )

    if user.id == current_user.id:
        raise HTTPException(
            status_code=400,
            detail="You cannot disable your own admin account",
        )

    if user.status == "DISABLED":
        raise HTTPException(
            status_code=409,
            detail="User is already disabled",
        )

    # Protect the last active admin in this workspace.
    if user.role == "ADMIN" and user.status == "ACTIVE":
        active_admin_count = db.query(User).filter(
            User.tenant_id == current_user.tenant_id,

            User.role == "ADMIN",
            User.status == "ACTIVE",
        ).count()

        if active_admin_count <= 1:
            raise HTTPException(
                status_code=400,
                detail="Cannot disable the last active admin",
            )

    now = datetime.now(timezone.utc)

    try:
        user.status = "DISABLED"

        # Revoke all active sessions and refresh tokens.
        revoke_user_sessions(
            user_id=user.id,
            db=db
        )

        # Revoke outstanding invitations.
        outstanding_invitations = db.query(Invitation).filter(
            Invitation.user_id == user.id,
            Invitation.used_at.is_(None),
            Invitation.revoked_at.is_(None),
        ).all()

        for invitation in outstanding_invitations:
            invitation.revoked_at = now

        audit = AuditLog(
            tenant_id=current_user.tenant_id,
            actor_user_id=current_user.id,
            target_user_id=user.id,
            action="USER_DISABLED",
            details={
                "email": user.email,
                "role": user.role,
                "revoked_invitations": len(outstanding_invitations),
                "reason": (request.reason.strip() if request and request.reason else None),
            },
        )

        db.add(audit)

        # Event: the session revoker signs them out everywhere, Coordinators get an in-app notice.
        coordinators = db.query(User.id).filter(
            User.tenant_id == current_user.tenant_id,
            User.role == "COORDINATOR",
            User.status == "ACTIVE",
        ).all()
        record_event(db, "user.disabled", current_user.tenant_id, {
            "user_id": str(user.id), "name": user.full_name, "email": user.email, "role": user.role,
            "by_id": str(current_user.id), "by_name": current_user.full_name,
            "notify_user_ids": [str(c[0]) for c in coordinators],
        })
        db.commit()
        db.refresh(user)

    except Exception:
        db.rollback()
        raise

    return {
        "message": "User disabled successfully",
        "user_id": user.id,
        "status": user.status,
    }

# to enable the user using userid
@router.patch(
    "/{user_id}/enable",
    response_model=AdminUserActionResponse,
)
def enable_workspace_user(
    user_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    user = db.query(User).filter(
        User.id == user_id,
        User.tenant_id == current_user.tenant_id,

    ).first()

    if not user:
        raise HTTPException(
            status_code=404,
            detail="User not found in this workspace",
        )

    if user.status != "DISABLED":
        raise HTTPException(
            status_code=409,
            detail="User is not disabled",
        )

    try:
        # A user without a permanent password must complete
        # the invitation/password setup process first.
        if user.password_hash is not None and user.is_email_verified:
            user.status = "ACTIVE"
        else:
            user.status = "PENDING"

        audit = AuditLog(
            tenant_id=current_user.tenant_id,
            actor_user_id=current_user.id,
            target_user_id=user.id,
            action="USER_ENABLED",
            details={
                "email": user.email,
                "role": user.role,
                "new_status": user.status,
            },
        )

        db.add(audit)
        db.commit()
        db.refresh(user)

    except Exception:
        db.rollback()
        raise

    return {
        "message": "User enabled successfully",
        "user_id": user.id,
        "status": user.status,
    }

#to update the user role using the user id
@router.patch(
    "/{user_id}/role",
    response_model=RoleUpdateResponse,
)
def update_user_role(
    user_id: UUID,
    request: RoleUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    user = db.query(User).filter(
        User.id == user_id,
        User.tenant_id == current_user.tenant_id,

    ).first()

    if not user:
        raise HTTPException(
            status_code=404,
            detail="User not found in this workspace",
        )

    if user.id == current_user.id and request.role != "ADMIN":
        raise HTTPException(
            status_code=400,
            detail="You cannot remove your own admin role",
        )

    if user.role == request.role:
        raise HTTPException(
            status_code=409,
            detail="User already has this role",
        )

    # Prevent demoting the last active admin.
    if (
        user.role == "ADMIN"
        and request.role != "ADMIN"
        and user.status == "ACTIVE"
    ):
        active_admin_count = db.query(User).filter(
            User.tenant_id == current_user.tenant_id,
            User.role == "ADMIN",
            User.status == "ACTIVE",
        ).count()

        if active_admin_count <= 1:
            raise HTTPException(
                status_code=400,
                detail="Cannot demote the last active admin",
            )

    previous_role = user.role

    try:
        user.role = request.role

        db.add(
            AuditLog(
                tenant_id=current_user.tenant_id,
                actor_user_id=current_user.id,
                target_user_id=user.id,
                action="USER_ROLE_CHANGED",
                details={
                    "email": user.email,
                    "previous_role": previous_role,
                    "new_role": request.role,
                },
            )
        )

        db.commit()
        db.refresh(user)

    except Exception:
        db.rollback()
        raise

    return {
        "message": "User role updated successfully",
        "user_id": user.id,
        "previous_role": previous_role,
        "new_role": user.role,
    }


# "Send reset link": for active users who are locked out, e-mails a 30-minute,
# single-use password reset link (PRD FRA6). The link itself is never returned.
@router.post("/{user_id}/reset-link", status_code=200)
def send_user_reset_link(
    user_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    user = db.query(User).filter(
        User.id == user_id,
        User.tenant_id == current_user.tenant_id,
    ).first()

    if not user:
        raise HTTPException(status_code=404, detail="User not found in this workspace")

    if user.status != "ACTIVE" or not user.is_email_verified:
        raise HTTPException(
            status_code=409,
            detail="Reset links can only be sent to active users.",
        )

    send_reset_link_to_user(user, db)

    db.add(
        AuditLog(
            tenant_id=current_user.tenant_id,
            actor_user_id=current_user.id,
            target_user_id=user.id,
            action="PASSWORD_RESET_LINK_SENT",
            details={"email": user.email},
        )
    )
    db.commit()

    return {"message": "Password reset link sent.", "expires_in_minutes": 30}


# Resend / "Invite again" by user id - no invitation UUID needed (PRD API surface).
@router.post("/{user_id}/resend", response_model=InvitationCreateResponse)
def resend_invite_for_user(
    user_id: UUID,
    request: ResendInviteRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    return resend_invitation_for_user(
        db=db,
        current_user=current_user,
        user_id=user_id,
        expiry_hours=request.expiry_hours if request else 24
    )


@router.post("/{user_id}/revoke")
def revoke_invite_for_user(
    user_id: UUID,
    request: RevokeInviteRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    return revoke_invitation_for_user(
        db=db,
        current_user=current_user,
        user_id=user_id,
        reason=request.reason if request else None
    )
