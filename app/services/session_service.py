import hashlib
import secrets
from sqlalchemy import text
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core import session_cookies
from app.core.security import create_access_token

from app.models.user import User
from app.models.user_session import UserSession
from app.models.session_refresh_token import SessionRefreshToken


REFRESH_TOKEN_DAYS = 30

# REFRESH TOKEN HASHING

def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(
        token.encode("utf-8")
    ).hexdigest()
#puts the company id on the DB session :RLS
def establish_tenant_context(db: Session, tenant_id):
    db.info["tenant_id"] = str(tenant_id)

    db.execute(
        text(
            "SELECT set_config("
            "'app.current_tenant_id', :tenant_id, true)"
        ),
        {"tenant_id": str(tenant_id)}
    )

# CREATE LOGIN SESSION


def create_login_session(user,db: Session,ip_address: str | None = None, user_agent: str | None = None):

    now = datetime.now(timezone.utc)

    session_expiry = now + timedelta(days=REFRESH_TOKEN_DAYS)

    try:

        # 1. Create user session.
        user_session = UserSession(
            user_id=user.id,
            expires_at=session_expiry,
            last_activity_at=now,
            ip_address=ip_address,
            user_agent=user_agent #browser and device desc
        )

        db.add(user_session)
        db.flush() #middle step - INSERT/UPDATE sent to Postgres, inside the open transaction

        # 2. Generate refresh token.
        raw_refresh_token = secrets.token_urlsafe(48)

        refresh_token = SessionRefreshToken(
            session_id=user_session.id,
            token_hash=hash_refresh_token(raw_refresh_token),
            expires_at=session_expiry
        )

        db.add(refresh_token)

        # 3. Update last login.
        user.last_login_at = now

        # Commit session, refresh token, and other pending
        # changes in this transaction.
        db.commit()

        db.refresh(user_session) #re-reads that row from Postgres

        return {
            "session": user_session,
            "refresh_token": raw_refresh_token
        }

    except Exception:
        db.rollback()
        raise



# ISSUE LOGIN TOKENS


def issue_login_tokens(
    user,
    db: Session,
    ip_address: str | None = None,
    user_agent: str | None = None
):

    result = create_login_session(
        user=user,
        db=db,
        ip_address=ip_address,
        user_agent=user_agent
    )

    user_session = result["session"]
    refresh_token = result["refresh_token"]

    access_token = create_access_token(
        user,
        session_id=str(user_session.id)
    )

    return session_cookies.deliver({
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "expires_in": settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
    }, refresh_max_age=REFRESH_TOKEN_DAYS * 86400)






def revoke_session_by_refresh_token(raw_refresh_token: str, db: Session) -> bool:
    """Logout: end the session this refresh token belongs to and revoke all its refresh tokens. False if it is unknown."""
    now = datetime.now(timezone.utc)
    token = db.query(SessionRefreshToken).filter(
        SessionRefreshToken.token_hash == hash_refresh_token(raw_refresh_token)
    ).first()
    if token is None:
        return False
    session = db.query(UserSession).filter(UserSession.id == token.session_id).with_for_update().first()
    if session is not None and session.revoked_at is None:
        session.revoked_at = now
    db.query(SessionRefreshToken).filter(
        SessionRefreshToken.session_id == token.session_id,
        SessionRefreshToken.revoked_at.is_(None),
    ).update({"revoked_at": now}, synchronize_session=False)
    db.commit()
    return True

#refresh login session
def refresh_login_session(
    raw_refresh_token: str,
    db: Session
):

    now = datetime.now(timezone.utc)

    token_hash = hash_refresh_token(raw_refresh_token)

    # 1. Lock refresh-token row.
    old_token = (
        db.query(SessionRefreshToken)
        .filter(
            SessionRefreshToken.token_hash == token_hash
        )
        .with_for_update()
        .first()
    )

    if not old_token:
        raise HTTPException(
            status_code=401,
            detail="Invalid refresh token."
        )

    # 2. Lock associated session.
    session = (db.query(UserSession).filter(UserSession.id == old_token.session_id)
        .with_for_update()
        .first()
    )

    if not session:
        raise HTTPException(
            status_code=401,
            detail="Session not found."
        )

    # 3. Detect refresh-token reuse.
    if (
        old_token.used_at is not None
        or old_token.revoked_at is not None
    ):

        session.revoked_at = now

        db.query(SessionRefreshToken).filter(
            SessionRefreshToken.session_id == session.id,
            SessionRefreshToken.revoked_at.is_(None)
        ).update(
            {"revoked_at": now},
            synchronize_session=False
        )

        db.commit()

        raise HTTPException(
            status_code=401,
            detail=(
                "Refresh token reuse detected. "
                "Please log in again."
            )
        )

    # 4. Validate session expiry.
    if (
        old_token.expires_at <= now
        or session.expires_at <= now
        or session.revoked_at is not None
    ):

        session.revoked_at = now
        old_token.revoked_at = now

        db.commit()

        raise HTTPException(
            status_code=401,
            detail="Session expired. Please log in again."
        )

    # 5. Validate user.
    user = (
        db.query(User)
        .filter(User.id == session.user_id)
        .first()
    )

    if not user:
        db.rollback()
        raise HTTPException(
            status_code=401,
            detail="Account is not eligible for login."
        )

    # Establish tenant context after identifying the user.
    establish_tenant_context(db, user.tenant_id)

    if (
        not user
        or user.status != "ACTIVE"
        or not user.is_email_verified
    ):

        session.revoked_at = now
        old_token.revoked_at = now

        db.commit()

        raise HTTPException(
            status_code=401,
            detail="Account is not eligible for login."
        )

    # 6. Enforce inactivity limit.
    inactivity_limit = (
        timedelta(minutes=30)
        if user.role == "ADMIN"
        else timedelta(days=7)
    )

    if now - session.last_activity_at > inactivity_limit:

        session.revoked_at = now
        old_token.revoked_at = now

        db.commit()

        raise HTTPException(
            status_code=401,
            detail=(
                "Session expired due to inactivity. "
                "Please log in again."
            )
        )

    # 7. Generate replacement refresh token.
    new_raw_token = secrets.token_urlsafe(48)

    new_token = SessionRefreshToken(
        session_id=session.id,
        token_hash=hash_refresh_token(new_raw_token),
        expires_at=session.expires_at
    )

    db.add(new_token)
    db.flush()

    # 8. Rotate old refresh token.
    old_token.used_at = now
    old_token.replaced_by_token_id = new_token.id

    session.last_activity_at = now

    # 9. Issue new access token.
    access_token = create_access_token(user,session_id=str(session.id))

    db.commit()

    return session_cookies.deliver({
        "access_token": access_token,
        "refresh_token": new_raw_token,
        "token_type": "bearer",
        "expires_in": settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
    }, refresh_max_age=max(60, int((session.expires_at - now).total_seconds())))
