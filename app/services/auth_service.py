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
    verify_password
)
from app.core.password_policy import enforce_password_policy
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
_DUMMY_HASH = hash_password("dummy-Password-for-timing-1!")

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
    existing_user = db.query(User).filter(User.email == email).first()

    if existing_user:
        raise HTTPException(status_code=409,detail=(
                "This company may already be registered. "
                "Please ask your company administrator for an invitation."
            )
        )

    enforce_password_policy(
        data.password,
        email=email,
        full_name=data.full_name,
        company=data.company_name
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
                purpose="EMAIL_VERIFICATION",
                company_id=admin.tenant_id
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
            purpose="EMAIL_VERIFICATION",
            company_id=user.tenant_id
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
    """
    Password sign-in. Never reveals whether an account exists: unknown user,
    wrong password, invited-but-not-joined and "no password yet" all return the
    same 401. The "disabled" message is shown only after a correct password.
    """
    email = email.lower().strip()

    user = db.query(User).filter(
        User.email == email
    ).first()

    invalid_credentials = HTTPException(
        status_code=401,
        detail="Invalid email or password."
    )

    # Constant-ish work for unknown users so timing does not leak existence.
    if not user or user.password_hash is None:
        verify_password(password, _DUMMY_HASH)
        raise invalid_credentials

    if not verify_password(password, user.password_hash):
        raise invalid_credentials

    # Correct password from here on, so account state can be explained.
    if user.status == "DISABLED":
        raise HTTPException(
            status_code=403,
            detail="This account is disabled. Ask your workspace admin to enable it."
        )

    if user.status != "ACTIVE" or not user.is_email_verified:
        raise invalid_credentials

    return issue_login_tokens(
        user=user,
        db=db
    )
