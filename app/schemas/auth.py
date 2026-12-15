from uuid import UUID
from pydantic import (
    BaseModel,
    EmailStr,
    Field,
    field_validator,
    model_validator
)

# ADMIN SIGNUP

class SignupRequest(BaseModel):

    full_name: str = Field(min_length=2, max_length=150)

    work_email: EmailStr

    company_name: str = Field(min_length=2, max_length=150)

    password: str = Field(min_length=12, max_length=72)

    @field_validator("full_name", "company_name")
    @classmethod
    def clean_text(cls, value):
        value = value.strip()

        if not value:
            raise ValueError("This field cannot be empty.")

        return value

    @field_validator("password")
    @classmethod
    def validate_password(cls, value):

        if len(value.encode("utf-8")) > 72:
            raise ValueError("Password exceeds bcrypt's 72-byte limit.")

        return value

    @model_validator(mode="after")
    def validate_password_not_email(self):

        if self.password.casefold() == str(self.work_email).casefold():
            raise ValueError("Password cannot be the same as your email.")

        return self




# Password LOGIN


class LoginRequest(BaseModel):

    email: EmailStr

    password: str = Field(
        min_length=1,
        max_length=72
    )



# SET PERMANENT PASSWORD


class SetPasswordRequest(BaseModel):

    new_password: str = Field(
        min_length=12,
        max_length=72
    )

    confirm_password: str = Field(
        min_length=12,
        max_length=72
    )

    @model_validator(mode="after")
    def validate_passwords(self):

        if self.new_password != self.confirm_password:
            raise ValueError("Passwords do not match.")

        if len(self.new_password.encode("utf-8")) > 72:
            raise ValueError("Password exceeds bcrypt's 72-byte limit.")

        password = self.new_password

        if not any(c.isupper() for c in password):
            raise ValueError("Password must contain an uppercase letter.")

        if not any(c.islower() for c in password):
            raise ValueError("Password must contain a lowercase letter.")

        if not any(c.isdigit() for c in password):
            raise ValueError("Password must contain a number.")

        if not any(not c.isalnum() for c in password):
            raise ValueError("Password must contain a special character.")

        return self

# PASSWORD RESET SCHEMAS

class PasswordResetRequest(BaseModel):
    email: EmailStr


class PasswordResetVerifyOTPRequest(BaseModel):
    email: EmailStr

    otp: str = Field(
        min_length=6,
        max_length=6
    )

    @field_validator("otp")
    @classmethod
    def validate_otp(cls, value):
        if not value.isdigit():
            raise ValueError("OTP must contain exactly six digits.")
        return value


class PasswordResetConfirmRequest(BaseModel):
    token: str = Field(min_length=20)

    new_password: str = Field(
        min_length=12,
        max_length=72
    )

    confirm_password: str = Field(
        min_length=12,
        max_length=72
    )

    @model_validator(mode="after")
    def validate_passwords(self):
        if self.new_password != self.confirm_password:
            raise ValueError("Passwords do not match.")

        if len(self.new_password.encode("utf-8")) > 72:
            raise ValueError("Password exceeds bcrypt's 72-byte limit.")

        password = self.new_password

        if not any(c.isupper() for c in password):
            raise ValueError("Password must contain an uppercase letter.")

        if not any(c.islower() for c in password):
            raise ValueError("Password must contain a lowercase letter.")

        if not any(c.isdigit() for c in password):
            raise ValueError("Password must contain a number.")

        if not any(not c.isalnum() for c in password):
            raise ValueError("Password must contain a special character.")

        return self


# EMAIL OTP VERIFICATION

class VerifyEmailRequest(BaseModel):

    email: EmailStr

    otp: str = Field(
        min_length=6,
        max_length=6
    )

    @field_validator("otp")
    @classmethod
    def validate_otp(cls, value):

        if not value.isdigit():
            raise ValueError("OTP must contain exactly six digits.")

        return value


# TOKEN RESPONSE
# RESEND EMAIL VERIFICATION OTP

class ResendVerificationOTPRequest(BaseModel):
    email: EmailStr

class TokenResponse(BaseModel):

    access_token: str

    token_type: str = "bearer"


# CURRENT USER RESPONSE

class CurrentUserResponse(BaseModel):

    user_id: UUID

    full_name: str

    email: EmailStr

    tenant_id: UUID

    role: str

    status: str

    is_email_verified: bool

# GENERAL MESSAGE RESPONSE

class MessageResponse(BaseModel):

    message: str
