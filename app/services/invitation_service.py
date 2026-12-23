
import hashlib
import secrets
import re

from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from fastapi import HTTPException
from sqlalchemy import func, text
from sqlalchemy.orm import Session

from app.models.user import User
from app.models.tenant import Tenant
from app.models.invitation import Invitation
from app.models.audit_log import AuditLog

from app.core.config import settings
from app.core.security import hash_password
from app.core.password_policy import enforce_password_policy
from app.services.email_service import send_invite_email
from app.services.session_service import issue_login_tokens


# TOKEN GENERATION

def generate_invitation_token() -> str:
    return secrets.token_urlsafe(48)


def hash_invitation_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def build_invitation_link(raw_token: str) -> str:
    return (
        f"{settings.FRONTEND_URL.rstrip('/')}"
        f"/accept-invitation?token={quote(raw_token)}"
    )


# TENANT CONTEXT


def establish_tenant_context(db: Session, tenant_id):
    db.info["tenant_id"] = str(tenant_id)

    # The current transaction may already have started.
    # Apply tenant context explicitly for this transaction.
    db.execute(
        text(
            "SELECT set_config("
            "'app.current_tenant_id', :tenant_id, true"
            ")"
        ),
        {"tenant_id": str(tenant_id)}
    )



# INVITATION AUTHORIZATION


def validate_invitation_permission(
    current_user: User,
    role: str
):
    if current_user.role != "ADMIN":
        raise HTTPException(
            status_code=403,
            detail="Only administrators can manage invitations."
        )

    allowed_roles = ["COORDINATOR", "MEMBER", "VIEWER"]

    if role not in allowed_roles:
        raise HTTPException(
            status_code=403,
            detail="You cannot invite or manage a user with this role."
        )


def validate_invitation_expiry(expiry_hours: int):
    if expiry_hours not in [24, 48, 168]:
        raise HTTPException(
            status_code=400,
            detail="Invitation expiry must be 24, 48, or 168 hours."
        )


def validate_invitation_state(
    invitation: Invitation,
    now: datetime
):
    #Every dead link is HTTP 410 with a message that says which kind.
    if invitation.used_at is not None:
        raise HTTPException(
            status_code=410,
            detail="This invitation has already been used."
        )

    if invitation.revoked_at is not None:
        if invitation.revocation_reason == "REPLACED":
            raise HTTPException(
                status_code=410,
                detail="This invitation has already been replaced by a newer one."
            )

        raise HTTPException(
            status_code=410,
            detail="This invitation was revoked."
        )

    if invitation.expires_at <= now:
        raise HTTPException(
            status_code=410,
            detail="This invitation has expired."
        )



# CREATE INVITATION
def create_invitation(
    db: Session,
    current_user: User,
    full_name: str,
    email: str,
    role: str,
    expiry_hours: int = 24,
    note: str | None = None
):
    email = email.lower().strip()

    validate_invitation_permission(current_user, role)
    validate_invitation_expiry(expiry_hours)

    tenant = db.query(Tenant).filter(
        Tenant.id == current_user.tenant_id
    ).first()

    if not tenant:
        raise HTTPException(
            status_code=404,
            detail="Tenant not found."
        )

    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise HTTPException(
            status_code=400,
            detail="Invalid email address."
        )

    email_domain = email.rsplit("@", 1)[-1].lower()

    if email_domain != tenant.email_domain.lower():
        raise HTTPException(
            status_code=400,
            detail="Email domain does not match your company domain."
        )

    existing_user = db.query(User).filter(User.email == email).first()

    now = datetime.now(timezone.utc)

    if existing_user:
        # "Invite again": a person whose invite was revoked or expired and who
        # never joined can be invited afresh. Anyone else is a real duplicate.
        live_invite = None
        if (
            existing_user.tenant_id == current_user.tenant_id
            and existing_user.status == "PENDING"
            and existing_user.password_hash is None
        ):
            live_invite = db.query(Invitation).filter(
                Invitation.user_id == existing_user.id,
                Invitation.used_at.is_(None),
                Invitation.revoked_at.is_(None),
                Invitation.expires_at > now
            ).first()

        reinvitable = (
            existing_user.tenant_id == current_user.tenant_id
            and existing_user.status == "PENDING"
            and existing_user.password_hash is None
            and live_invite is None
        )

        if not reinvitable:
            raise HTTPException(
                status_code=409,
                detail="A user with this email already exists."
            )

    raw_token = generate_invitation_token()

    try:
        if existing_user:
            new_user = existing_user
            new_user.full_name = full_name
            new_user.role = role
            new_user.is_email_verified = False
        else:
            new_user = User(
                tenant_id=current_user.tenant_id,
                full_name=full_name,
                email=email,
                password_hash=None,
                role=role,
                status="PENDING",
                is_email_verified=False
            )

            db.add(new_user)
            db.flush()

        invitation = Invitation(
            user_id=new_user.id,
            temp_password_hash=None,
            token_hash=hash_invitation_token(raw_token),
            expires_at=now + timedelta(hours=expiry_hours)
        )

        db.add(invitation)

        db.add(
            AuditLog(
                tenant_id=current_user.tenant_id,
                actor_user_id=current_user.id,
                target_user_id=new_user.id,
                action="USER_INVITED",
                details={
                    "email": email,
                    "role": role,
                    "expiry_hours": expiry_hours
                }
            )
        )

        db.commit()
        db.refresh(new_user)
        db.refresh(invitation)

    except Exception:
        db.rollback()
        raise

    invitation_link = build_invitation_link(raw_token)

    try:
        send_invite_email(
            recipient=email,
            link=invitation_link,
            first_name=full_name,
            inviter_name=current_user.full_name,
            company=tenant.name,
            role=role,
            expires_at=invitation.expires_at,
            note=note,
            company_id=current_user.tenant_id
        )

    except Exception as exc:
        # Keep the invitation record so an administrator
        # can regenerate and retry delivery.
        raise HTTPException(
            status_code=503,
            detail=(
                "Invitation was created, but email delivery failed. "
                "Regenerate the invitation to retry."
            )
        ) from exc

    return {
        "message": "Invitation email sent successfully",
        "user_id": str(new_user.id),
        "invitation_id": str(invitation.id),
        "email": new_user.email,
        "role": new_user.role,
        "expires_in_hours": expiry_hours
    }


# REGENERATE / RESEND INVITATION

def regenerate_invitation(
    db: Session,
    current_user: User,
    invitation_id,
    expiry_hours: int = 24
):
    if current_user.role not in ["ADMIN"]:
        raise HTTPException(
            status_code=403,
            detail="You are not allowed to regenerate invitations."
        )

    validate_invitation_expiry(expiry_hours)

    now = datetime.now(timezone.utc)

    try:
        old_invitation = (
            db.query(Invitation)
            .join(User, Invitation.user_id == User.id)
            .filter(
                Invitation.id == invitation_id,
                User.tenant_id == current_user.tenant_id
            )
            .with_for_update()
            .first()
        )

        if not old_invitation:
            raise HTTPException(
                status_code=404,
                detail="Invitation not found."
            )

        invited_user = (
            db.query(User)
            .filter(
                User.id == old_invitation.user_id,
                User.tenant_id == current_user.tenant_id
            )
            .with_for_update()
            .first()
        )

        if not invited_user:
            raise HTTPException(
                status_code=404,
                detail="Invited user not found."
            )

        validate_invitation_permission(
            current_user,
            invited_user.role
        )

        if old_invitation.used_at is not None:
            raise HTTPException(
                status_code=409,
                detail="This invitation has already been used."
            )

        if old_invitation.revoked_at is not None:
            raise HTTPException(
                status_code=409,
                detail="This invitation has already been revoked."
            )

        if invited_user.status != "PENDING":
            raise HTTPException(
                status_code=409,
                detail="Only pending users can receive a new invitation."
            )

        resend_count = (
            db.query(func.count(AuditLog.id))
            .filter(
                AuditLog.tenant_id == current_user.tenant_id,
                AuditLog.target_user_id == invited_user.id,
                AuditLog.action == "INVITATION_REGENERATED",
                AuditLog.created_at >= now - timedelta(hours=24)
            )
            .scalar()
        )

        if resend_count >= 5:
            raise HTTPException(
                status_code=429,
                detail=(
                    "Maximum of five invitation resends "
                    "per user per day reached."
                )
            )

        raw_token = generate_invitation_token()

        old_invitation.revoked_at = now
        old_invitation.revocation_reason = "REPLACED"

        new_invitation = Invitation(
            user_id=invited_user.id,
            temp_password_hash=None,
            token_hash=hash_invitation_token(raw_token),
            expires_at=now + timedelta(hours=expiry_hours)
        )

        db.add(new_invitation)

        db.add(
            AuditLog(
                tenant_id=current_user.tenant_id,
                actor_user_id=current_user.id,
                target_user_id=invited_user.id,
                action="INVITATION_REGENERATED",
                details={
                    "old_invitation_id": str(old_invitation.id),
                    "expiry_hours": expiry_hours
                }
            )
        )

        db.commit()
        db.refresh(new_invitation)

    except HTTPException:
        db.rollback()
        raise

    except Exception:
        db.rollback()
        raise

    invitation_link = build_invitation_link(raw_token)

    tenant = db.query(Tenant).filter(Tenant.id == current_user.tenant_id).first()

    try:
        send_invite_email(
            recipient=invited_user.email,
            link=invitation_link,
            first_name=invited_user.full_name,
            inviter_name=current_user.full_name,
            company=tenant.name if tenant else "your company",
            role=invited_user.role,
            expires_at=new_invitation.expires_at,
            company_id=current_user.tenant_id
        )

    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=(
                "New invitation was created, but email delivery failed. "
                "Regenerate it again to retry."
            )
        ) from exc

    return {
        "message": "New invitation link sent successfully",
        "user_id": str(invited_user.id),
        "invitation_id": str(new_invitation.id),
        "email": invited_user.email,
        "role": invited_user.role,
        "expires_in_hours": expiry_hours
    }



# REVOKE INVITATION
def revoke_invitation(
    db: Session,
    current_user: User,
    invitation_id
):
    if current_user.role not in ["ADMIN"]:
        raise HTTPException(
            status_code=403,
            detail="You are not allowed to revoke invitations."
        )

    try:
        invitation = (
            db.query(Invitation)
            .join(User, Invitation.user_id == User.id)
            .filter(
                Invitation.id == invitation_id,
                User.tenant_id == current_user.tenant_id
            )
            .with_for_update()
            .first()
        )

        if not invitation:
            raise HTTPException(
                status_code=404,
                detail="Invitation not found."
            )

        invited_user = (
            db.query(User)
            .filter(
                User.id == invitation.user_id,
                User.tenant_id == current_user.tenant_id
            )
            .with_for_update()
            .first()
        )

        if not invited_user:
            raise HTTPException(
                status_code=404,
                detail="Invited user not found."
            )

        validate_invitation_permission(
            current_user,
            invited_user.role
        )

        if invitation.used_at is not None:
            raise HTTPException(
                status_code=409,
                detail="This invitation has already been used."
            )

        if invitation.revoked_at is not None:
            raise HTTPException(
                status_code=409,
                detail="This invitation has already been revoked."
            )

        invitation.revoked_at = datetime.now(timezone.utc)
        invitation.revocation_reason = "REVOKED"

        db.add(
            AuditLog(
                tenant_id=current_user.tenant_id,
                actor_user_id=current_user.id,
                target_user_id=invited_user.id,
                action="INVITATION_REVOKED",
                details={
                    "invitation_id": str(invitation.id)
                }
            )
        )

        db.commit()

        return {
            "message": "Invitation revoked successfully",
            "invitation_id": str(invitation.id)
        }

    except HTTPException:
        db.rollback()
        raise

    except Exception:
        db.rollback()
        raise



# VERIFY INVITATION EMAIL
def verify_invitation(
    db: Session,
    raw_token: str
):
    token_hash = hash_invitation_token(raw_token)
    now = datetime.now(timezone.utc)

    try:
        invitation = (
            db.query(Invitation)
            .filter(Invitation.token_hash == token_hash)
            .with_for_update()
            .first()
        )

        if not invitation:
            raise HTTPException(
                status_code=400,
                detail="Invalid invitation link."
            )

        validate_invitation_state(invitation, now)

        user = (
            db.query(User)
            .filter(User.id == invitation.user_id)
            .with_for_update()
            .first()
        )

        if not user:
            raise HTTPException(
                status_code=404,
                detail="Invited user not found."
            )

        establish_tenant_context(db, user.tenant_id)

        if user.status != "PENDING":
            raise HTTPException(
                status_code=409,
                detail="This user is not awaiting invitation acceptance."
            )

        user.is_email_verified = True

        db.add(
            AuditLog(
                tenant_id=user.tenant_id,
                actor_user_id=user.id,
                target_user_id=user.id,
                action="INVITATION_EMAIL_VERIFIED",
                details={
                    "invitation_id": str(invitation.id)
                }
            )
        )

        db.commit()

        return {
            "message": "Invitation email verified successfully.",
            "email_verified": True,
            "password_setup_required": True
        }

    except HTTPException:
        db.rollback()
        raise

    except Exception:
        db.rollback()
        raise



# ACCEPT INVITATION / SET PASSWORD

def accept_invitation(
    db: Session,
    raw_token: str,
    new_password: str
):
    token_hash = hash_invitation_token(raw_token)
    now = datetime.now(timezone.utc)

    try:
        invitation = (
            db.query(Invitation)
            .filter(Invitation.token_hash == token_hash)
            .with_for_update()
            .first()
        )

        if not invitation:
            raise HTTPException(
                status_code=400,
                detail="Invalid invitation link."
            )

        validate_invitation_state(invitation, now)

        user = (
            db.query(User)
            .filter(User.id == invitation.user_id)
            .with_for_update()
            .first()
        )

        if not user:
            raise HTTPException(
                status_code=404,
                detail="Invited user not found."
            )

        establish_tenant_context(db, user.tenant_id)

        if user.status != "PENDING":
            raise HTTPException(
                status_code=409,
                detail="This user is not awaiting invitation acceptance."
            )

        tenant = db.query(Tenant).filter(Tenant.id == user.tenant_id).first()

        enforce_password_policy(
            new_password,
            email=user.email,
            full_name=user.full_name,
            company=tenant.name if tenant else None
        )

        # The invite link was delivered to this inbox, which proves the email.
        user.is_email_verified = True
        user.password_hash = hash_password(new_password)
        user.status = "ACTIVE"

        invitation.used_at = now

        db.add(
            AuditLog(
                tenant_id=user.tenant_id,
                actor_user_id=user.id,
                target_user_id=user.id,
                action="INVITATION_ACCEPTED",
                details={
                    "invitation_id": str(invitation.id)
                }
            )
        )

        # issue_login_tokens -> create_login_session -> db.commit()
        # This commit includes the account activation, invitation
        # consumption, audit event, session, and refresh token.
        tokens = issue_login_tokens(
            user=user,
            db=db
        )

        return {
            "message": "Invitation accepted successfully.",
            **tokens
        }

    except HTTPException:
        db.rollback()
        raise

    except Exception:
        db.rollback()
        raise




# BY-USER HELPERS (the admin UI never handles invitation UUIDs)

def latest_invitations(db: Session, user_ids) -> dict:
    #Newest invitation per user (the newest invite wins )
    ids = list(user_ids)
    if not ids:
        return {}

    rows = (
        db.query(Invitation)
        .filter(Invitation.user_id.in_(ids))
        .order_by(Invitation.user_id, Invitation.created_at.desc())
        .distinct(Invitation.user_id)
        .all()
    )
    return {inv.user_id: inv for inv in rows}


def invite_status_for(user: User, invitation: Invitation | None, now: datetime) -> str | None:
    #SENT / EXPIRED / REVOKED for a person who has not joined, else None.
    if invitation is None or user.status != "PENDING" or invitation.used_at is not None:
        return None
    if invitation.revoked_at is not None:
        return "REVOKED"
    if invitation.expires_at <= now:
        return "EXPIRED"
    return "SENT"


def attach_invite_info(db: Session, users: list[User]) -> list[User]:
    #Decorate users with invite_status / invitation_id / invite_expires_at.
    now = datetime.now(timezone.utc)
    latest = latest_invitations(db, [u.id for u in users])

    for u in users:
        inv = latest.get(u.id)
        u.invite_status = invite_status_for(u, inv, now)
        u.invitation_id = inv.id if inv and u.invite_status else None
        u.invite_expires_at = inv.expires_at if inv and u.invite_status else None

    return users


def _tenant_user_or_404(db: Session, current_user: User, user_id) -> User:
    user = db.query(User).filter(User.id == user_id,User.tenant_id == current_user.tenant_id).first()

    if not user:
        raise HTTPException(status_code=404, detail="User not found in this workspace")

    return user


def resend_invitation_for_user(
    db: Session,
    current_user: User,
    user_id,
    expiry_hours: int = 24
):

    #Resend (sent / expired invites) or "Invite again" (revoked invites) for a
    #person, found by user id.

    if current_user.role != "ADMIN":
        raise HTTPException(status_code=403, detail="Only administrators can manage invitations.")

    user = _tenant_user_or_404(db, current_user, user_id)
    invitation = latest_invitations(db, [user.id]).get(user.id)

    if user.status != "PENDING" or invitation is None or invitation.used_at is not None:
        raise HTTPException(
            status_code=409,
            detail="Only people who have not joined yet can receive an invite."
        )

    if invitation.revoked_at is not None and invitation.revocation_reason != "REPLACED":
        return create_invitation(
            db=db,
            current_user=current_user,
            full_name=user.full_name,
            email=user.email,
            role=user.role,
            expiry_hours=expiry_hours
        )

    return regenerate_invitation(
        db=db,
        current_user=current_user,
        invitation_id=invitation.id,
        expiry_hours=expiry_hours
    )


def revoke_invitation_for_user(db: Session, current_user: User, user_id, reason: str | None = None):
    if current_user.role != "ADMIN":
        raise HTTPException(status_code=403, detail="Only administrators can manage invitations.")

    user = _tenant_user_or_404(db, current_user, user_id)
    invitation = latest_invitations(db, [user.id]).get(user.id)

    if invitation is None:
        raise HTTPException(status_code=404, detail="Invitation not found.")

    result = revoke_invitation(db=db, current_user=current_user, invitation_id=invitation.id)

    if reason and reason.strip():
        db.add(
            AuditLog(
                tenant_id=current_user.tenant_id,
                actor_user_id=current_user.id,
                target_user_id=user.id,
                action="INVITATION_REVOKE_REASON",
                details={"reason": reason.strip(), "invitation_id": str(invitation.id)}
            )
        )
        db.commit()

    return result
