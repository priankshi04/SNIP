import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session
from jose import JWTError

from app.database.connection import get_db
from app.schemas.auth import (
    SignupRequest,
    LoginRequest,
    SetPasswordRequest,
    VerifyEmailRequest,
    ResendVerificationOTPRequest
)

from app.services.auth_service import (
    signup_admin,
    verify_admin_email,
    resend_admin_verification_otp,
    login_user,
    set_permanent_password
)
from app.schemas.session import (
    RefreshTokenRequest,
    SessionTokenResponse
)

from app.services.session_service import refresh_login_session

from app.core.security import decode_token
from app.core.dependencies import get_current_user
from app.models.user import User


router = APIRouter(prefix="/auth",tags=["Authentication"])

setup_bearer = HTTPBearer()

# ADMIN SIGNUP
@router.post("/signup", status_code=status.HTTP_202_ACCEPTED)
def signup(data: SignupRequest,db: Session = Depends(get_db)):
    return signup_admin(data, db)


# EMAIL OTP VERIFICATION

@router.post("/verify-email")
def verify_email(data: VerifyEmailRequest,db: Session = Depends(get_db)):

    return verify_admin_email(email=str(data.email),otp=data.otp,db=db)

# RESEND EMAIL VERIFICATION OTP

@router.post("/resend-verification-otp")
def resend_verification_otp(data: ResendVerificationOTPRequest,db: Session = Depends(get_db)):
    return resend_admin_verification_otp(email=str(data.email),db=db)

# LOGIN

@router.post("/login")
def login(data: LoginRequest,db: Session = Depends(get_db)):

    return login_user(email=str(data.email),password=data.password,db=db)



# SET PERMANENT PASSWORD

@router.post("/set-password")
def set_password(data: SetPasswordRequest,
    credentials: HTTPAuthorizationCredentials = Depends(setup_bearer),
    db: Session = Depends(get_db)
):

    try:
        payload = decode_token(credentials.credentials)

        if payload.get("type") != "password_setup":
            raise HTTPException(status_code=401,detail="A password setup token is required.")

        user_id = uuid.UUID(payload.get("sub"))
        tenant_id = uuid.UUID(payload.get("tenant_id"))


    except (JWTError, ValueError, TypeError):
        raise HTTPException(status_code=401,detail="Invalid or expired password setup token.")
    # Establish trusted tenant context from the signed token.
    db.info["tenant_id"] = str(tenant_id)
    user = db.query(User).filter(User.id == user_id, User.tenant_id == tenant_id).first()

    if not user or user.status == "DISABLED":
        raise HTTPException(status_code=403,detail="Account is unavailable.")

    if user.password_hash is not None:
        raise HTTPException(status_code=400,detail="Permanent password has already been set.")

    return set_permanent_password(user=user,new_password=data.new_password,db=db)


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
        "is_email_verified": current_user.is_email_verified
    }

#refresh token to get new access token if expires
@router.post("/refresh",response_model=SessionTokenResponse)
def refresh_token(data: RefreshTokenRequest,db: Session = Depends(get_db)):
    return refresh_login_session(raw_refresh_token=data.refresh_token,db=db)

