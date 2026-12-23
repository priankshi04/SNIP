from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.models.user import User

from app.schemas.otp import (
    OTPRequest,
    OTPVerify,
    OTPRequestResponse,
    OTPLoginResponse
)

from app.services.otp_service import (
    create_otp_challenge,
    verify_otp_challenge
)

from app.services.email_service import send_otp_email
from app.services.session_service import issue_login_tokens
from app.services.rate_limit_service import enforce_auth_rate_limit, get_client_ip


router = APIRouter(
    prefix="/auth/otp",
    tags=["OTP Authentication"]
)

# REQUEST EMAIL LOGIN OTP

@router.post("/request", response_model=OTPRequestResponse)
def request_login_otp(
    data: OTPRequest,
    request: Request,
    db: Session = Depends(get_db)
):

    email = str(data.email).lower().strip()
    enforce_auth_rate_limit(request, email)

    user = db.query(User).filter(
        User.email == email
    ).first()

    generic_response = {
        "message": "If your account is eligible, a sign-in code will be sent to your email."
    }

    # Do not create a valid challenge for unknown or ineligible accounts.
    if (
        not user
        or user.status != "ACTIVE"
        or not user.is_email_verified
    ):
        return generic_response

    otp, challenge = create_otp_challenge(
        db=db,
        email=email,
        purpose="EMAIL_LOGIN",
        user_id=user.id
    )

    try:
        send_otp_email(
            recipient=email,
            otp=otp,
            purpose="EMAIL_LOGIN",
            company_id=user.tenant_id
        )
    except Exception:
        # Invalidate the challenge if email delivery fails.
        challenge.invalidated_at = datetime.now(timezone.utc)
        db.commit()

        raise HTTPException(
            status_code=503,
            detail="Unable to send the sign-in code. Please try again."
        )

    return generic_response


# VERIFY EMAIL LOGIN OTP

@router.post("/verify", response_model=OTPLoginResponse)
def verify_login_otp(data: OTPVerify,request: Request,db: Session = Depends(get_db)):

    email = str(data.email).lower().strip()

    user = db.query(User).filter(
        User.email == email
    ).first()

    if (not user
        or user.status != "ACTIVE"
        or not user.is_email_verified
    ):
        raise HTTPException(status_code=401,detail="Invalid or expired sign-in code.")

    try:
        verify_otp_challenge(db=db,email=email,purpose="EMAIL_LOGIN",entered_otp=data.otp)
    except ValueError:
        raise HTTPException(status_code=401,detail="Invalid or expired sign-in code.")

    user_agent = request.headers.get("user-agent")
    ip_address = get_client_ip(request)

    return issue_login_tokens(user=user,db=db,ip_address=ip_address,user_agent=user_agent)
