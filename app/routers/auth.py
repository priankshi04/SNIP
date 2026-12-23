import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session
from jose import JWTError

from app.database.connection import get_db
from app.schemas.auth import (
    SignupRequest,
    LoginRequest,
    VerifyEmailRequest,
    ResendVerificationOTPRequest
)

from app.services.auth_service import (
    signup_admin,
    verify_admin_email,
    resend_admin_verification_otp,
    login_user
)
from app.schemas.session import (
    RefreshTokenRequest,
    SessionTokenResponse
)

from app.services.session_service import refresh_login_session, revoke_session_by_refresh_token
from app.core import session_cookies

from app.core.security import decode_token
from app.core.config import settings
from app.core.dependencies import get_current_user
from app.services.rate_limit_service import enforce_auth_rate_limit
from app.models.user import User


router = APIRouter(prefix="/auth",tags=["Authentication"])

setup_bearer = HTTPBearer()

# ADMIN SIGNUP
@router.post("/signup", status_code=status.HTTP_202_ACCEPTED)
def signup(data: SignupRequest, request: Request, db: Session = Depends(get_db)):
    enforce_auth_rate_limit(request, str(data.work_email), scope="signup")
    return signup_admin(data, db)


# EMAIL OTP VERIFICATION

@router.post("/verify-email")
def verify_email(data: VerifyEmailRequest,db: Session = Depends(get_db)):

    return verify_admin_email(email=str(data.email),otp=data.otp,db=db)

# RESEND EMAIL VERIFICATION OTP

@router.post("/resend-verification-otp")
def resend_verification_otp(data: ResendVerificationOTPRequest, request: Request, db: Session = Depends(get_db)):
    enforce_auth_rate_limit(request, str(data.email), scope="signup")
    return resend_admin_verification_otp(email=str(data.email),db=db)

# LOGIN

@router.post("/login")
def login(data: LoginRequest, request: Request, db: Session = Depends(get_db)):
    enforce_auth_rate_limit(request, str(data.email))

    return login_user(email=str(data.email),password=data.password,db=db)



# CURRENT Authenticated USER

@router.get("/me")
def get_me(current_user: User = Depends(get_current_user)):


    return {
        "user_id": str(current_user.id),
        "full_name": current_user.full_name,
        "email": current_user.email,
        "tenant_id": str(current_user.tenant_id),
        "role": current_user.role,
        "status": current_user.status,
        "is_email_verified": current_user.is_email_verified,
    }

#refresh token to get new access token if expires
@router.post("/refresh",response_model=SessionTokenResponse)
def refresh_token(request: Request, data: RefreshTokenRequest | None = None, db: Session = Depends(get_db)):
    raw = data.refresh_token if data else None
    if not raw:
        # the web client keeps the refresh token in an HttpOnly cookie; a cookie-authenticated POST needs the CSRF token
        raw = request.cookies.get(session_cookies.REFRESH_COOKIE)
        if raw:
            session_cookies.require_csrf(request)
    if not raw:
        raise HTTPException(status_code=401, detail="Refresh token missing.")
    try:
        return refresh_login_session(raw_refresh_token=raw, db=db)
    except HTTPException as exc:
        if exc.status_code == 401:
            session_cookies.clear()                    # a refused refresh ends the browser's session
        raise


@router.post("/logout", status_code=204)
def logout(request: Request, data: RefreshTokenRequest | None = None, db: Session = Depends(get_db)):
    """End this session on the server and delete the web client's cookies. Never fails: logging out twice is fine."""
    raw = (data.refresh_token if data else None) or request.cookies.get(session_cookies.REFRESH_COOKIE)
    if raw and not (data and data.refresh_token):
        session_cookies.require_csrf(request)          # the cookie, not a header, identifies the caller here
    if raw:
        revoke_session_by_refresh_token(raw, db)
    session_cookies.clear()
    return Response(status_code=204)

