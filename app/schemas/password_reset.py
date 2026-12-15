
from pydantic import BaseModel, EmailStr, Field


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordOTPRequest(BaseModel):
    email: EmailStr
    otp: str = Field(
        min_length=6,
        max_length=6,
        pattern=r"^\d{6}$"
    )
    new_password: str = Field(
        min_length=12,
        max_length=72
    )


class ResetPasswordLinkRequest(BaseModel):
    token: str = Field(min_length=20)
    new_password: str = Field(
        min_length=12,
        max_length=72
    )


class PasswordResetResponse(BaseModel):
    message: str
