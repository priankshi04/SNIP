import secrets
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from authlib.integrations.base_client.errors import OAuthError

from app.database.connection import get_db
from app.core.config import settings
from app.core.google_oauth import oauth

from app.models.user import User
from app.models.external_identity import ExternalIdentity

from app.services.session_service import issue_login_tokens


router = APIRouter(
    prefix="/auth/google",
    tags=["Google OAuth"]
)



# GOOGLE LOGIN

@router.get("/login")
async def google_login(request: Request):

    google = oauth.create_client("google")

    nonce = secrets.token_urlsafe(32)

    return await google.authorize_redirect(
        request,
        settings.GOOGLE_REDIRECT_URI,
        nonce=nonce
    )



# GOOGLE CALLBACK

@router.get("/callback")
async def google_callback(
    request: Request,
    db: Session = Depends(get_db)
):
    google = oauth.create_client("google")

    try:
        # to exchange authorization code.
        # Authlib validates state and uses the stored PKCE verifier.
        token = await google.authorize_access_token(request)

        # 2. Authlib validates the ID token, including signature,
        # issuer, audience, expiry and nonce.
        claims = token.get("userinfo")

        if not claims:
            raise HTTPException(status_code=401,detail="Google ID token validation failed.")

        google_sub = claims.get("sub")

        if not google_sub:
            raise HTTPException(status_code=401,detail="Google subject identifier is missing.")

        # 3. Find an existing Google identity.
        identity = (
            db.query(ExternalIdentity)
            .filter(
                ExternalIdentity.provider == "GOOGLE",
                ExternalIdentity.provider_user_id == google_sub
            )
            .first()
        )

        if identity:
            # Existing identity: use stable Google subject.
            user = (
                db.query(User)
                .filter(User.id == identity.user_id)
                .first()
            )

            if not user:
                raise HTTPException(status_code=401,detail="Linked SNIP account was not found.")

        else:
            # 4. First-time linking requires verified email.
            google_email = claims.get("email")
            email_verified = claims.get("email_verified")
            if not google_email or email_verified is not True:
                raise HTTPException(status_code=403,detail="A verified Google email is required.")

            google_email = google_email.strip().lower()

            # 5. Find the existing SNIP account.
            user = (
                db.query(User)
                .filter(func.lower(User.email) == google_email)
                .with_for_update()
                .first()
            )

            if not user:
                raise HTTPException(
                    status_code=403,
                    detail=("No SNIP account is associated with this ""Google email. Contact your administrator."
                    )
                )

            # 6. Validate SNIP account before linking.
            if (
                user.status != "ACTIVE"
                or not user.is_email_verified
            ):
                raise HTTPException(status_code=403,detail="SNIP account is not eligible for login.")

            # 7. Prevent another Google account from being linked.
            existing_link = (db.query(ExternalIdentity)
                .filter(ExternalIdentity.user_id == user.id,ExternalIdentity.provider == "GOOGLE")
                .first()
            )

            if existing_link:
                raise HTTPException(
                    status_code=409,
                    detail="A different Google account is already linked."
                )

            # 8. Create the external identity.
            identity = ExternalIdentity(user_id=user.id,provider="GOOGLE",provider_user_id=google_sub,email_at_provider=google_email)
            db.add(identity)
            db.flush()

        # 9. Check SNIP account on every login.
        if (
            user.status != "ACTIVE"
            or not user.is_email_verified
        ):
            raise HTTPException(status_code=403,detail="SNIP account is not eligible for login.")

        # 10. Issue SNIP authentication tokens only.
        result = issue_login_tokens(user=user,db=db,ip_address=(request.client.host if request.client else None),
            user_agent=request.headers.get("user-agent")
        )

        return {
            "message": "Google login successful.",
            "user_id": str(user.id),
            "email": user.email,
            "role": user.role,
            **result
        }

    except HTTPException:
        db.rollback()
        raise

    except OAuthError:
        db.rollback()
        raise HTTPException(status_code=401,detail="Google authentication failed.")

    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409,detail="Google identity is already linked.")

    except Exception:
        db.rollback()
        raise HTTPException(status_code=500,detail="Google login failed due to an internal error." )
