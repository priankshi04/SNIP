from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.services.rate_limit_service import enforce_auth_rate_limit

from app.schemas.password_reset import (
    ForgotPasswordRequest,
    ResetPasswordOTPRequest,
    ResetPasswordLinkRequest,
    PasswordResetResponse
)

from app.services.password_reset_service import (
    request_password_reset_otp,
    reset_password_with_otp,
    request_password_reset_link,
    reset_password_with_link
)
router = APIRouter(
    prefix="/auth/password",
    tags=["Password Recovery"]
)
# REQUEST RESET OTP
@router.post("/forgot/otp",response_model=PasswordResetResponse)
def forgot_password_otp(data: ForgotPasswordRequest, request: Request, db: Session = Depends(get_db)):
    enforce_auth_rate_limit(request, str(data.email))
    return request_password_reset_otp(email=str(data.email),db=db)

# VERIFY OTP AND RESET PASSWORD
@router.post("/reset/otp/verify",response_model=PasswordResetResponse)
def reset_password_otp(data: ResetPasswordOTPRequest,db: Session = Depends(get_db)):
    return reset_password_with_otp(email=str(data.email),otp=data.otp,new_password=data.new_password,db=db)

# REQUEST RESET MAGIC LINK

@router.post("/forgot/link",response_model=PasswordResetResponse)
def forgot_password_link(data: ForgotPasswordRequest, request: Request, db: Session = Depends(get_db)):
    enforce_auth_rate_limit(request, str(data.email))
    return request_password_reset_link(email=str(data.email),db=db)

# VERIFY LINK AND RESET PASSWORD


@router.post("/reset/link/verify",response_model=PasswordResetResponse)
def reset_password_link(data: ResetPasswordLinkRequest,db: Session = Depends(get_db)):
    return reset_password_with_link(raw_token=data.token,new_password=data.new_password,db=db)
