import hashlib
import secrets

from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import hash_password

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


RESET_LINK_EXPIRY_MINUTES = 15


def validate_new_password(password: str):

    if len(password.encode("utf-8")) > 72:
        raise HTTPException(
            status_code=400,
            detail="Password cannot exceed 72 UTF-8 bytes."
        )

    if (
        not any(c.islower() for c in password)
        or not any(c.isupper() for c in password)
        or not any(c.isdigit() for c in password)
        or not any(not c.isalnum() for c in password)
    ):
        raise HTTPException(
            status_code=400,
            detail=(
                "Password must contain uppercase, lowercase, "
                "a number, and a special character."
            )
        )

def revoke_user_sessions(user_id, db):
    now = datetime.now(timezone.utc)

    # Find all sessions belonging to this user.
    session_ids = db.query(UserSession.id).filter(
        UserSession.user_id == user_id,
        UserSession.revoked_at.is_(None)
    ).subquery()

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
            purpose="PASSWORD_RESET_OTP"
        )
    except Exception:
        challenge.invalidated_at = datetime.now(timezone.utc)
        db.commit()

        raise HTTPException(
            status_code=503,
            detail="Unable to send the reset code. Please try again."
        )

    return generic_response



# VERIFY OTP AND RESET PASSWORD


def reset_password_with_otp(
    email: str,
    otp: str,
    new_password: str,
    db: Session
):

    email = email.lower().strip()

    validate_new_password(new_password)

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
            purpose="PASSWORD_RESET_LINK"
        )
    except Exception:
        challenge.invalidated_at = datetime.now(timezone.utc)
        db.commit()

        raise HTTPException(
            status_code=503,
            detail="Unable to send the reset link. Please try again."
        )

    return generic_response



# VERIFY LINK AND RESET PASSWORD

def reset_password_with_link(
    raw_token: str,
    new_password: str,
    db: Session
):

    validate_new_password(new_password)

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
