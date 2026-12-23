import hashlib

from app.messaging.events import record_event
import secrets

from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import hash_password
from app.core.password_policy import enforce_password_policy

from app.models.user import User
from app.models.auth_challenge import AuthChallenge
from app.models.user_session import UserSession
from app.models.session_refresh_token import SessionRefreshToken

from app.services.otp_service import (
    create_otp_challenge,
    verify_otp_challenge
)

from app.services.email_service import (
    send_otp_email,
    send_magic_link_email
)


# PRD FRA6 / email template: reset links live 30 minutes and work once.
RESET_LINK_EXPIRY_MINUTES = 30

# Email template "auth.password_reset_otp": max 3 codes per hour.
RESET_OTP_MAX_PER_HOUR = 3


def validate_new_password(password: str, user: User | None = None):
    """Apply the shared password policy (12+ chars, mixed, not the email...)."""
    enforce_password_policy(
        password,
        email=user.email if user else None,
        full_name=user.full_name if user else None,
    )


def revoke_user_sessions(user_id, db):
    now = datetime.now(timezone.utc)

    # Find all sessions belonging to this user.
    session_ids = select(UserSession.id).where(
        UserSession.user_id == user_id,
        UserSession.revoked_at.is_(None)
    )

    # Revoke all active refresh tokens belonging to those sessions.
    db.query(SessionRefreshToken).filter(
        SessionRefreshToken.session_id.in_(session_ids),
        SessionRefreshToken.revoked_at.is_(None)
    ).update(
        {"revoked_at": now},
        synchronize_session=False
    )

    # Revoke all active sessions.
    db.query(UserSession).filter(
        UserSession.user_id == user_id,
        UserSession.revoked_at.is_(None)
    ).update(
        {"revoked_at": now},
        synchronize_session=False
    )


# REQUEST PASSWORD RESET OTP


def request_password_reset_otp(email: str, db: Session):

    email = email.lower().strip()

    user = db.query(User).filter(
        User.email == email,
        User.status == "ACTIVE",
        User.is_email_verified.is_(True)
    ).first()

    generic_response = {
        "message": (
            "If your account is eligible, "
            "password reset instructions will be sent."
        )
    }

    if not user:
        return generic_response

    recent_codes = db.query(AuthChallenge).filter(
        AuthChallenge.email == email,
        AuthChallenge.purpose == "PASSWORD_RESET_OTP",
        AuthChallenge.created_at >= datetime.now(timezone.utc) - timedelta(hours=1)
    ).count()

    # Same generic answer so the limit cannot be used to probe accounts.
    if recent_codes >= RESET_OTP_MAX_PER_HOUR:
        return generic_response

    otp, challenge = create_otp_challenge(
        db=db,
        email=email,
        purpose="PASSWORD_RESET_OTP",
        user_id=user.id
    )

    try:
        send_otp_email(
            recipient=email,
            otp=otp,
            purpose="PASSWORD_RESET_OTP",
            company_id=user.tenant_id
        )
    except Exception:
        challenge.invalidated_at = datetime.now(timezone.utc)
        db.commit()

        raise HTTPException(
            status_code=503,
            detail="Unable to send the reset code. Please try again."
        )

    # Event for the audit listener. It carries only the user id: never the code or a link.
    record_event(db, "password.reset_requested", user.tenant_id, {"user_id": str(user.id), "via": "otp"})
    db.commit()

    return generic_response



# VERIFY OTP AND RESET PASSWORD


def reset_password_with_otp(
    email: str,
    otp: str,
    new_password: str,
    db: Session
):

    email = email.lower().strip()

    user = db.query(User).filter(
        User.email == email,
        User.status == "ACTIVE",
        User.is_email_verified.is_(True)
    ).first()

    if not user:
        raise HTTPException(
            status_code=400,
            detail="Invalid or expired reset code."
        )

    validate_new_password(new_password, user)

    try:
        challenge = verify_otp_challenge(
            db=db,
            email=email,
            purpose="PASSWORD_RESET_OTP",
            entered_otp=otp
        )
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="Invalid or expired reset code."
        )

    if challenge.user_id != user.id:
        raise HTTPException(
            status_code=400,
            detail="Invalid or expired reset code."
        )

    try:
        user.password_hash = hash_password(new_password)

        revoke_user_sessions(
            user_id=user.id,
            db=db
        )

        db.commit()

        return {
            "message": "Password reset successfully. Please log in again."
        }

    except Exception:
        db.rollback()
        raise



# REQUEST PASSWORD RESET MAGIC LINK


def request_password_reset_link(email: str, db: Session):

    email = email.lower().strip()

    user = db.query(User).filter(
        User.email == email,
        User.status == "ACTIVE",
        User.is_email_verified.is_(True)
    ).first()

    generic_response = {
        "message": (
            "If your account is eligible, "
            "password reset instructions will be sent."
        )
    }

    if not user:
        return generic_response

    send_reset_link_to_user(user, db)

    return generic_response


def send_reset_link_to_user(user: User, db: Session) -> None:
    """
    Create a single-use, 30-minute reset link for ``user`` and e-mail it.
    Any earlier unused link is cancelled. Used by "Forgot password" (link
    option) and by the admin's "Send reset link" action.
    """
    email = user.email.lower()
    now = datetime.now(timezone.utc)

    try:
        # Invalidate previous unused reset links.
        db.query(AuthChallenge).filter(
            AuthChallenge.email == email,
            AuthChallenge.purpose == "PASSWORD_RESET_LINK",
            AuthChallenge.consumed_at.is_(None),
            AuthChallenge.invalidated_at.is_(None)
        ).update(
            {"invalidated_at": now},
            synchronize_session=False
        )

        raw_token = secrets.token_urlsafe(48)

        token_hash = hashlib.sha256(
            raw_token.encode("utf-8")
        ).hexdigest()

        challenge = AuthChallenge(
            user_id=user.id,
            email=email,
            purpose="PASSWORD_RESET_LINK",
            code_hash=None,
            token_hash=token_hash,
            expires_at=now + timedelta(
                minutes=RESET_LINK_EXPIRY_MINUTES
            ),
            attempt_count=0,
            max_attempts=1
        )

        db.add(challenge)
        db.commit()
        db.refresh(challenge)

    except Exception:
        db.rollback()
        raise

    reset_url = (
        f"{settings.FRONTEND_URL.rstrip('/')}"
        f"/reset-password?token={quote(raw_token)}"
    )

    try:
        send_magic_link_email(
            recipient=email,
            link=reset_url,
            purpose="PASSWORD_RESET_LINK",
            company_id=user.tenant_id
        )
    except Exception:
        challenge.invalidated_at = datetime.now(timezone.utc)
        db.commit()

        raise HTTPException(
            status_code=503,
            detail="Unable to send the reset link. Please try again."
        )

    record_event(db, "password.reset_requested", user.tenant_id, {"user_id": str(user.id), "via": "link"})
    db.commit()



# VERIFY LINK AND RESET PASSWORD

def reset_password_with_link(
    raw_token: str,
    new_password: str,
    db: Session
):

    token_hash = hashlib.sha256(
        raw_token.encode("utf-8")
    ).hexdigest()

    now = datetime.now(timezone.utc)

    try:
        challenge = db.query(AuthChallenge).filter(
            AuthChallenge.token_hash == token_hash,
            AuthChallenge.purpose == "PASSWORD_RESET_LINK",
            AuthChallenge.consumed_at.is_(None),
            AuthChallenge.invalidated_at.is_(None)
        ).with_for_update().first()

        if not challenge or challenge.expires_at <= now:
            raise HTTPException(
                status_code=400,
                detail="Invalid or expired reset link."
            )

        user = db.query(User).filter(
            User.id == challenge.user_id,
            User.status == "ACTIVE",
            User.is_email_verified.is_(True)
        ).first()

        if not user:
            raise HTTPException(
                status_code=400,
                detail="Invalid or expired reset link."
            )

        validate_new_password(new_password, user)

        challenge.consumed_at = now
        user.password_hash = hash_password(new_password)

        revoke_user_sessions(
            user_id=user.id,
            db=db
        )

        db.commit()

        return {
            "message": "Password reset successfully. Please log in again."
        }

    except Exception:
        db.rollback()
        raise
