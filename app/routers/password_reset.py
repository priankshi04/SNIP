from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database.connection import get_db

from app.schemas.password_reset import (
    ForgotPasswordRequest,
    ResetPasswordOTPRequest,
    ResetPasswordLinkRequest,
    PasswordResetResponse
)
from app.schemas.auth import (
    PasswordResetRequest,
    PasswordResetVerifyOTPRequest,
    PasswordResetConfirmRequest
)

from app.services.password_reset_service import (
    request_password_reset_otp,
    reset_password_with_otp,
    request_password_reset_link,
    reset_password_with_link
)
from app.services.auth_service import (
    request_password_reset,
    verify_password_reset_otp,
    confirm_password_reset
)
router = APIRouter(
    prefix="/auth/password",
    tags=["Password Recovery"]
)
# REQUEST RESET OTP
@router.post("/forgot/otp",response_model=PasswordResetResponse)
def forgot_password_otp(data: ForgotPasswordRequest,db: Session = Depends(get_db)):
    return request_password_reset_otp(email=str(data.email),db=db)

# VERIFY OTP AND RESET PASSWORD
@router.post("/reset/otp/verify",response_model=PasswordResetResponse)
def reset_password_otp(data: ResetPasswordOTPRequest,db: Session = Depends(get_db)):
    return reset_password_with_otp(email=str(data.email),otp=data.otp,new_password=data.new_password,db=db)

# REQUEST RESET MAGIC LINK

@router.post("/forgot/link",response_model=PasswordResetResponse)
def forgot_password_link(data: ForgotPasswordRequest,db: Session = Depends(get_db)):
    return request_password_reset_link(email=str(data.email),db=db)

# VERIFY LINK AND RESET PASSWORD


@router.post("/reset/link/verify",response_model=PasswordResetResponse)
def reset_password_link(data: ResetPasswordLinkRequest,db: Session = Depends(get_db)):
    return reset_password_with_link(raw_token=data.token,new_password=data.new_password,db=db)

# PASSWORD RESET – REQUEST OTP

@router.post("/password-reset/request")
def password_reset_request(
    data: PasswordResetRequest,
    db: Session = Depends(get_db)
):
    return request_password_reset(
        email=str(data.email),
        db=db
    )


# PASSWORD RESET – VERIFY OTP

@router.post("/password-reset/verify-otp")
def password_reset_verify_otp(
    data: PasswordResetVerifyOTPRequest,
    db: Session = Depends(get_db)
):
    return verify_password_reset_otp(
        email=str(data.email),
        otp=data.otp,
        db=db
    )


# PASSWORD RESET – CONFIRM NEW PASSWORD

@router.post("/password-reset/confirm")
def password_reset_confirm(
    data: PasswordResetConfirmRequest,
    db: Session = Depends(get_db)
):
    return confirm_password_reset(
        raw_token=data.token,
        new_password=data.new_password,
        db=db
    )