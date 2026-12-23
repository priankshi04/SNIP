import uuid #used to uniquely identify information in computer systems
# without needing a central authority to coordinate them.

from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException, Request, Response
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from jose import JWTError
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.core import session_cookies
from app.core.security import decode_token
from app.models.user import User
from app.models.user_session import UserSession
from app.services.rate_limit_service import enforce_user_rate_limit


bearer_scheme = HTTPBearer(auto_error=False) #creates a security rule in FastAPI that automatically
# checks incoming requests for an Authorization: Bearer <token> header


def get_current_user(
    request: Request,
    response: Response,
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db)
):
    # An Authorization header wins. Otherwise the web client's HttpOnly cookie is used, and a state-changing request
    # authenticated that way must carry the CSRF token (core/session_cookies.py).
    if credentials is not None:
        token = credentials.credentials
    else:
        token = request.cookies.get(session_cookies.ACCESS_COOKIE)
        if not token:
            # the web client's access cookie simply expires: 401 makes it refresh; other clients keep the old 403
            raise HTTPException(status_code=401 if session_cookies.is_web(request) else 403, detail="Not authenticated")
        session_cookies.require_csrf(request)
    #open and reading the token

    try:
        payload = decode_token(token)

        if payload.get("type") != "access":
            raise HTTPException(status_code=401,detail="Invalid access token.")
#conversion of user id and session id into uuid
        user_id = uuid.UUID(payload.get("sub"))
        session_id = uuid.UUID(payload.get("session_id"))
        tenant_id = uuid.UUID(payload.get("tenant_id"))

    except (JWTError, ValueError, TypeError):
        raise HTTPException(status_code=401,detail="Invalid or expired token.")
        # Store authenticated tenant context in SQLAlchemy session.
        # The after_begin event applies it to every transaction.
    db.info["tenant_id"] = str(tenant_id) #rls
# LOad User
    user = db.query(User).filter(User.id == user_id, User.tenant_id==tenant_id).first() #to check is the user is in the database
    if not user:
        raise HTTPException(status_code=401,detail="User account not found.")
    # check account status
    if user.status != "ACTIVE":
        raise HTTPException(status_code=401,detail="Your account is not active.")

    if not user.is_email_verified:
        raise HTTPException(status_code=403,detail="Please verify your email first."    )
#validate tenant
    if user.tenant_id != tenant_id: # to check if the user was removed from that workspace or switched organizations
        raise HTTPException(status_code=401,detail="Invalid token context.")
        # Set authenticated user context for subsequent transactions.
    db.info["user_id"] = str(user.id)
    db.info["user_role"] = user.role
    # Validate the database session
    user_session = db.query(UserSession).filter(
        UserSession.id == session_id,
        UserSession.user_id == user.id
    ).first()
#JWTs cannot be canceled once issued—they stay valid until they expire.
    # Checking UserSession in the database solves that problem- session exists or not, admin has revoked or not, expired or not
    if not user_session:
        raise HTTPException(status_code=401,detail="Session not found.")

    now = datetime.now(timezone.utc)

    if user_session.revoked_at is not None:
        raise HTTPException(status_code=401,detail="This session has been revoked.")

    if user_session.expires_at <= now:
        raise HTTPException(status_code=401,detail="Session has expired.")

    # Apply inactivity limits
    inactivity_limit = (
        timedelta(minutes=30) #admin access is 30 mins
        if user.role == "ADMIN"
        else timedelta(days=7) #other users 7 days before being logged out of inactivity
    )

    if user_session.last_activity_at < now - inactivity_limit:
        user_session.revoked_at = now
        db.commit()

        raise HTTPException(status_code=401,detail="Session expired due to inactivity.")

    # Update session activity
    user_session.last_activity_at = now
    db.commit()

    # Authenticated API: 120 requests / minute / user (fails open).
    enforce_user_rate_limit(user.id, response)

    return user


def require_admin(current_user: User = Depends(get_current_user)):
    if current_user.role != "ADMIN":
        raise HTTPException(status_code=403,detail="Admin access required")

    return current_user

