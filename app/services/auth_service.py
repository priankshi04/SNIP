from datetime import datetime, timedelta, timezone
from app.core.config import settings
from fastapi import HTTPException
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from app.models.tenant import Tenant
from sqlalchemy import text

from app.models.user import User
from app.models.invitation import Invitation
from sqlalchemy.exc import IntegrityError
from app.core.security import (
    hash_password,
    verify_password,
    create_password_setup_token
)
import hashlib
import secrets

from urllib.parse import urlencode

from app.models.user_session import UserSession
from app.models.session_refresh_token import SessionRefreshToken


from app.services.email_service import (
    send_otp_email,
    send_magic_link_email
)

from app.services.email_service import send_otp_email
from app.services.otp_service import (
    create_otp_challenge,
    verify_otp_challenge
)
from app.services.session_service import issue_login_tokens
from app.models.auth_challenge import AuthChallenge
import logging

logger = logging.getLogger("SNIP")
# ADMIN SIGNUP
PUBLIC_EMAIL_DOMAINS = {
    "gmail.com",
    "googlemail.com",
    "yahoo.com",
    "yahoo.co.in",
    "outlook.com",
    "hotmail.com",
    "live.com",
    "icloud.com",
    "me.com",
    "aol.com",
    "proton.me",
    "protonmail.com",
    "zoho.com",
    "yandex.com",
}

def signup_admin(data, db: Session):

    email = str(data.work_email).strip().lower()

    # Derive company domain directly from the work email.
    domain = email.rsplit("@", 1)[1].lower()

    # Reject public email providers.
    if domain in PUBLIC_EMAIL_DOMAINS:
        raise HTTPException(
            status_code=400,
            detail="Please use your company email address to register."
        )

    # Check whether this company already exists.
    existing_tenant = db.query(Tenant).filter(
        Tenant.email_domain == domain
    ).first()

    if existing_tenant:
        raise HTTPException(
            status_code=409,
            detail=(
                "This company may already be registered. "
                "Please ask your company administrator for an invitation."
            )
        )

    # Prevent duplicate user registration.
    existing_user = db.query(User).filter(
        User.email == email
    ).first()

    if existing_user:
        raise HTTPException(
            status_code=409,
            detail=(
                "This company may already be registered. "
                "Please ask your company administrator for an invitation."
            )
        )

    try:

        # 1. Create the company (tenant).
        tenant = Tenant(
            name=data.company_name,
            email_domain=domain
        )

        db.add(tenant)
        db.flush()

        # 2. Create the first Admin.
        admin = User(
            tenant_id=tenant.id,
            full_name=data.full_name,
            email=email,
            password_hash=hash_password(data.password),
            role="ADMIN",
            status="PENDING",
            is_email_verified=False
        )

        db.add(admin)
        db.flush()

        # 3. Generate the email verification OTP.
        otp, challenge = create_otp_challenge(
            db=db,
            email=email,
            purpose="EMAIL_VERIFICATION",
            user_id=admin.id
        )

        # 4. Send OTP to the Admin.
        try:
            send_otp_email(
                recipient=email,
                otp=otp,
                purpose="EMAIL_VERIFICATION"
            )

        except Exception as exc:
            raise HTTPException(
                status_code=503,
                detail=(
                    "Account created, but verification email "
                    "could not be sent. Please request a new OTP."
                )
            ) from exc

        # 5. Return signup response.
        return {
            "message": (
                "Admin account created. "
                "A verification OTP has been sent to your email."
            ),
            "tenant_id": str(tenant.id),
            "user_id": str(admin.id),
            "email": email,
            "otp_expires_in_minutes": 10
        }

    except IntegrityError:
        db.rollback()

        raise HTTPException(
            status_code=409,
            detail=(
                "This company may already be registered. "
                "Please ask your company administrator for an invitation."
            )
        )

    except HTTPException:
        db.rollback()
        raise

    except Exception as exc:
        db.rollback()
        logger.exception("Admin signup failed")

        raise HTTPException(
            status_code=500,
            detail="Unable to create admin account. Please try again."
        ) from exc



# EMAIL VERIFICATION

# EMAIL OTP VERIFICATION

def verify_admin_email(
    email: str,
    otp: str,
    db: Session
):

    email = email.lower().strip()

    try:
        # Verify OTP
        challenge = verify_otp_challenge(
            db=db,
            email=email,
            purpose="EMAIL_VERIFICATION",
            entered_otp=otp
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc)
        )

    # Find the user associated with this OTP challenge
    user = db.query(User).filter(
        User.id == challenge.user_id,
        User.email == email
    ).first()

    if not user:
        raise HTTPException(
            status_code=404,
            detail="User account not found."
        )

    if user.status == "DISABLED":
        raise HTTPException(
            status_code=403,
            detail="This account is disabled."
        )

    if user.is_email_verified:
        raise HTTPException(
            status_code=400,
            detail="Email is already verified."
        )

    try:
        user.is_email_verified = True
        user.status = "ACTIVE"

        db.commit()

        return {
            "message": "Email verified successfully. Your Admin account is now active. You can log in."
        }

    except Exception:
        db.rollback()
        raise


# RESEND ADMIN SIGNUP OTP

def resend_admin_verification_otp(
    email: str,
    db: Session
):
    email = email.lower().strip()

    # Find the account
    user = db.query(User).filter(
        User.email == email,
        User.role == "ADMIN"
    ).first()

    # Use a generic response to avoid revealing account details.
    generic_response = {
        "message": (
            "If the account is eligible, a new verification OTP "
            "has been sent."
        )
    }

    if not user:
        return generic_response

    if user.status == "DISABLED" or user.is_email_verified:
        return generic_response

    if user.status != "PENDING":
        return generic_response

    now = datetime.now(timezone.utc)
    window_start = now - timedelta(hours=24)

    # Count signup OTP challenges created during the last 24 hours.
    # Initial signup OTP counts as the first challenge.
    challenge_count = db.query(AuthChallenge).filter(
        AuthChallenge.user_id == user.id,
        AuthChallenge.email == email,
        AuthChallenge.purpose == "EMAIL_VERIFICATION",
        AuthChallenge.created_at >= window_start
    ).count()

    # One initial OTP + maximum five resend requests.
    if challenge_count >= 6:
        raise HTTPException(
            status_code=429,
            detail=(
                "OTP resend limit reached. "
                "Please try again after 24 hours."
            )
        )

    try:
        # This invalidates the previous unused OTP and creates a new one.
        otp, challenge = create_otp_challenge(
            db=db,
            email=email,
            purpose="EMAIL_VERIFICATION",
            user_id=user.id
        )

        # Send the new OTP.
        send_otp_email(
            recipient=email,
            otp=otp,
            purpose="EMAIL_VERIFICATION"
        )

        return {
            "message": "A new verification OTP has been sent.",
            "otp_expires_in_minutes": 10,
            "resends_remaining": 5 - (challenge_count)
        }

    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=(
                "Unable to send verification OTP. "
                "Please try again later."
            )
        ) from exc


# LOGIN

def login_user(email: str, password: str, db: Session):

    email = email.lower().strip()

    user = db.query(User).filter(
        User.email == email
    ).first()

    # Generic response avoids revealing whether an email exists.
    invalid_credentials = HTTPException(status_code=401,detail="Invalid email or password.")

    if not user:
        raise invalid_credentials

    if user.status == "DISABLED":
        raise HTTPException(status_code=403,detail="This account is disabled.")

    # First-time login for an invited member.
    if user.password_hash is None and user.status == "PENDING":

        invitation = db.query(Invitation).filter(
            Invitation.user_id == user.id,
            Invitation.used_at.is_(None),
            Invitation.revoked_at.is_(None),
            Invitation.expires_at > datetime.now(timezone.utc)
        ).order_by(
            Invitation.created_at.desc()
        ).first()

        if not invitation:
            raise invalid_credentials


        if not verify_password(password, invitation.temp_password_hash):
            raise invalid_credentials

        return {
            "message": "Temporary credentials verified. Set your permanent password.",
            "requires_password_setup": True,
            "access_token": create_password_setup_token(user),
            "token_type": "bearer"
        }

    if user.password_hash is None:
        raise invalid_credentials

    # Normal admin/member login.
    if not verify_password(password, user.password_hash):
        raise invalid_credentials

    if not user.is_email_verified:
        raise HTTPException(status_code=403,detail="Please verify your email before logging in.")

    if user.status != "ACTIVE":
        raise HTTPException(status_code=403,detail="Your account is not active.")
    return issue_login_tokens(
          user=user,
          db=db
    )



# FIRST-TIME PERMANENT PASSWORD
def set_permanent_password(user: User,new_password: str,db: Session):

    now = datetime.now(timezone.utc)

    # 1. Find the latest valid invitation

    invitation = db.query(Invitation).filter(
        Invitation.user_id == user.id,
        Invitation.used_at.is_(None),
        Invitation.revoked_at.is_(None),
        Invitation.expires_at > now
    ).order_by(
        Invitation.created_at.desc()
    ).first()

    if not invitation:
        raise HTTPException(status_code=403,detail="No valid invitation found. Contact your administrator.")

    # 2. Prevent temporary password reuse

    if verify_password(new_password, invitation.temp_password_hash):
        raise HTTPException(status_code=400,detail="Permanent password cannot be the temporary password.")

    try:

        # 3. Set permanent password

        user.password_hash = hash_password(new_password)

        user.status = "ACTIVE"

        user.is_email_verified = True

        # 4. Mark invitation as used

        invitation.used_at = now

        user.last_login_at = now

        # 5. Commit transaction

        db.commit()

        db.refresh(user)

        return {
            "message": "Password set successfully.",
            **issue_login_tokens(
                user=user,
                db=db
            )
        }

    except Exception:
        db.rollback()
        raise

# PASSWORD RESET – REQUEST OTP

def request_password_reset(email: str, db: Session):

    email = email.lower().strip()

    generic_response = {
        "message": (
            "If the account is eligible, "
            "a password reset OTP has been sent."
        )
    }

    user = db.query(User).filter(
        User.email == email
    ).first()

    # Do not reveal whether an account exists.
    if (
        not user
        or user.status != "ACTIVE"
        or not user.is_email_verified
    ):
        return generic_response

    try:
        otp, challenge = create_otp_challenge(
            db=db,
            email=email,
            purpose="PASSWORD_RESET_OTP",
            user_id=user.id
        )

        send_otp_email(
            recipient=email,
            otp=otp,
            purpose="PASSWORD_RESET"
        )

        return generic_response

    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=503,
            detail="Unable to send password reset OTP. Please try again."
        ) from exc


# PASSWORD RESET – VERIFY OTP AND SEND RESET LINK

def verify_password_reset_otp(
    email: str,
    otp: str,
    db: Session
):

    email = email.lower().strip()

    try:
        otp_challenge = verify_otp_challenge(
            db=db,
            email=email,
            purpose="PASSWORD_RESET_OTP",
            entered_otp=otp
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc)
        )

    user = db.query(User).filter(
        User.id == otp_challenge.user_id,
        User.email == email
    ).first()

    if (
        not user
        or user.status != "ACTIVE"
        or not user.is_email_verified
    ):
        raise HTTPException(
            status_code=400,
            detail="Password reset is unavailable for this account."
        )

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

        # Generate a cryptographically secure reset token.
        raw_token = secrets.token_urlsafe(48)

        token_hash = hashlib.sha256(
            raw_token.encode("utf-8")
        ).hexdigest()

        reset_challenge = AuthChallenge(
            user_id=user.id,
            email=email,
            purpose="PASSWORD_RESET_LINK",
            code_hash=None,
            token_hash=token_hash,
            expires_at=now + timedelta(minutes=30),
            attempt_count=0,
            max_attempts=1
        )

        db.add(reset_challenge)
        db.commit()

        # Build frontend reset URL.
        reset_url = (
            f"{settings.FRONTEND_URL.rstrip('/')}"
            f"/reset-password?"
            f"{urlencode({'token': raw_token})}"
        )

        send_magic_link_email(
            recipient=email,
            link=reset_url,
            purpose="PASSWORD_RESET"
        )

        return {
            "message": "OTP verified. Password reset link sent.",
            "link_expires_in_minutes": 30
        }

    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=503,
            detail="Unable to create password reset link."
        ) from exc


# PASSWORD RESET – CONFIRM NEW PASSWORD

def confirm_password_reset(
    raw_token: str,
    new_password: str,
    db: Session
):

    now = datetime.now(timezone.utc)

    token_hash = hashlib.sha256(
        raw_token.encode("utf-8")
    ).hexdigest()

    challenge = db.query(AuthChallenge).filter(
        AuthChallenge.token_hash == token_hash,
        AuthChallenge.purpose == "PASSWORD_RESET_LINK",
        AuthChallenge.consumed_at.is_(None),
        AuthChallenge.invalidated_at.is_(None)
    ).with_for_update().first()

    if not challenge:
        raise HTTPException(
            status_code=400,
            detail="Invalid or already used password reset link."
        )

    if challenge.expires_at <= now:
        challenge.invalidated_at = now
        db.commit()

        raise HTTPException(
            status_code=400,
            detail="Password reset link has expired."
        )

    user = db.query(User).filter(
        User.id == challenge.user_id,
        User.email == challenge.email
    ).with_for_update().first()

    if (
        not user
        or user.status != "ACTIVE"
        or not user.is_email_verified
    ):
        raise HTTPException(
            status_code=403,
            detail="Account is not eligible for password reset."
        )

    try:
        # Update password.
        user.password_hash = hash_password(new_password)

        # Consume reset link.
        challenge.consumed_at = now

        # Revoke every active user session.
        db.query(UserSession).filter(
            UserSession.user_id == user.id,
            UserSession.revoked_at.is_(None)
        ).update(
            {"revoked_at": now},
            synchronize_session=False
        )

        # Revoke every active refresh token belonging
        # to this user's sessions.
        db.query(SessionRefreshToken).filter(
            SessionRefreshToken.session_id.in_(
                db.query(UserSession.id).filter(
                    UserSession.user_id == user.id
                )
            ),
            SessionRefreshToken.revoked_at.is_(None)
        ).update(
            {"revoked_at": now},
            synchronize_session=False
        )

        # Invalidate any other unused reset links.
        db.query(AuthChallenge).filter(
            AuthChallenge.user_id == user.id,
            AuthChallenge.purpose == "PASSWORD_RESET_LINK",
            AuthChallenge.id != challenge.id,
            AuthChallenge.consumed_at.is_(None),
            AuthChallenge.invalidated_at.is_(None)
        ).update(
            {"invalidated_at": now},
            synchronize_session=False
        )

        db.commit()

        return {
            "message": (
                "Password reset successfully. "
                "Please log in with your new password."
            )
        }

    except Exception:
        db.rollback()
        raise