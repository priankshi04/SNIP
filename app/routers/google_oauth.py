import hashlib
import secrets

from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlencode

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from authlib.integrations.base_client.errors import OAuthError

from app.database.connection import get_db
from app.core.config import settings
from app.core.google_oauth import oauth

from app.models.user import User
from app.models.external_identity import ExternalIdentity
from app.models.google_auth_code import GoogleAuthCode

from app.services.session_service import issue_login_tokens


router = APIRouter(
    prefix="/auth/google",
    tags=["Google OAuth"],
)

GOOGLE_CODE_EXPIRE_SECONDS = 120


def hash_google_code(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def _login_error_redirect(message: str) -> RedirectResponse:
    """
    The callback is a browser navigation, so errors must land on a Snip page
    with a readable message, not on a raw JSON body.
    """
    target = f"{settings.FRONTEND_URL.rstrip('/')}/login?google_error={quote(message)}"
    return RedirectResponse(url=target, status_code=303)


# GOOGLE LOGIN

@router.get("/login")
async def google_login(request: Request):
    google = oauth.create_client("google")

    nonce = secrets.token_urlsafe(32)

    return await google.authorize_redirect(
        request,
        settings.GOOGLE_REDIRECT_URI,
        nonce=nonce,
        secure=False,
    )


# GOOGLE CALLBACK

@router.get("/callback")
async def google_callback(
    request: Request,
    db: Session = Depends(get_db),
):
    google = oauth.create_client("google")

    try:
        token = await google.authorize_access_token(request)

        claims = token.get("userinfo")

        if not claims:
            raise HTTPException(
                status_code=401,
                detail="Google ID token validation failed.",
            )

        google_sub = claims.get("sub")

        if not google_sub:
            raise HTTPException(
                status_code=401,
                detail="Google subject identifier is missing.",
            )

        identity = (
            db.query(ExternalIdentity)
            .filter(
                ExternalIdentity.provider == "GOOGLE",
                ExternalIdentity.provider_user_id == google_sub,
            )
            .first()
        )

        if identity:
            user = (
                db.query(User)
                .filter(User.id == identity.user_id)
                .first()
            )

            if not user:
                raise HTTPException(
                    status_code=401,
                    detail="Linked SNIP account was not found.",
                )

        else:
            google_email = claims.get("email")
            email_verified = claims.get("email_verified")

            if not google_email or email_verified is not True:
                raise HTTPException(
                    status_code=403,
                    detail="A verified Google email is required.",
                )

            google_email = google_email.strip().lower()

            user = (
                db.query(User)
                .filter(func.lower(User.email) == google_email)
                .with_for_update()
                .first()
            )

            if not user:
                raise HTTPException(
                    status_code=403,
                    detail=(
                        "No SNIP account is associated with this "
                        "Google email. Contact your administrator."
                    ),
                )

            if user.status != "ACTIVE" or not user.is_email_verified:
                raise HTTPException(
                    status_code=403,
                    detail="SNIP account is not eligible for login.",
                )

            existing_link = (
                db.query(ExternalIdentity)
                .filter(
                    ExternalIdentity.user_id == user.id,
                    ExternalIdentity.provider == "GOOGLE",
                )
                .first()
            )

            if existing_link:
                raise HTTPException(
                    status_code=409,
                    detail="A different Google account is already linked.",
                )

            identity = ExternalIdentity(
                user_id=user.id,
                provider="GOOGLE",
                provider_user_id=google_sub,
                email_at_provider=google_email,
            )

            db.add(identity)
            db.flush()

        if user.status != "ACTIVE" or not user.is_email_verified:
            raise HTTPException(
                status_code=403,
                detail="SNIP account is not eligible for login.",
            )

        # Create a random, short-lived, single-use code.
        raw_code = secrets.token_urlsafe(32)

        auth_code = GoogleAuthCode(
            user_id=user.id,
            code_hash=hash_google_code(raw_code),
            expires_at=(
                datetime.now(timezone.utc)
                + timedelta(seconds=GOOGLE_CODE_EXPIRE_SECONDS)
            ),
        )

        db.add(auth_code)
        db.commit()

        frontend_callback = (
            f"{settings.FRONTEND_URL.rstrip('/')}/auth/google/callback"
        )

        redirect_url = (
            f"{frontend_callback}?{urlencode({'code': raw_code})}"
        )

        return RedirectResponse(
            url=redirect_url,
            status_code=303,
        )

    except HTTPException as exc:
        db.rollback()
        return _login_error_redirect(str(exc.detail))

    except OAuthError:
        db.rollback()
        return _login_error_redirect("Google sign-in failed. Please try again.")

    except IntegrityError:
        db.rollback()
        return _login_error_redirect("This Google account is already linked to another user.")

    except Exception:
        db.rollback()
        return _login_error_redirect("Google sign-in failed. Please try again.")


# EXCHANGE GOOGLE CODE FOR SNIP SESSION TOKENS

class GoogleCodeExchangeRequest(BaseModel):
    code: str


@router.post("/exchange")
def exchange_google_code(
    payload: GoogleCodeExchangeRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    code_hash = hash_google_code(payload.code)

    auth_code = (
        db.query(GoogleAuthCode)
        .filter(GoogleAuthCode.code_hash == code_hash)
        .with_for_update()
        .first()
    )

    if not auth_code:
        raise HTTPException(
            status_code=401,
            detail="Invalid Google login code.",
        )

    now = datetime.now(timezone.utc)

    if auth_code.used_at is not None:
        raise HTTPException(
            status_code=401,
            detail="Google login code has already been used.",
        )

    if auth_code.expires_at <= now:
        raise HTTPException(
            status_code=401,
            detail="Google login code has expired. Please try again.",
        )

    user = (
        db.query(User)
        .filter(User.id == auth_code.user_id)
        .first()
    )

    if (
        not user
        or user.status != "ACTIVE"
        or not user.is_email_verified
    ):
        raise HTTPException(
            status_code=403,
            detail="SNIP account is not eligible for login.",
        )

    # Consume the code before issuing tokens.
    # The row lock prevents concurrent reuse.
    auth_code.used_at = now
    db.commit()

    result = issue_login_tokens(
        user=user,
        db=db,
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )

    return {
        "message": "Google login successful.",
        **result,
    }
