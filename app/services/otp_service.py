import hashlib
import hmac
import secrets

from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.auth_challenge import AuthChallenge


# PRD FRA1 / email templates: every OTP lives 10 minutes.
OTP_EXPIRY_MINUTES = {
    "EMAIL_VERIFICATION": 10,
    "EMAIL_LOGIN": 10,
    "PASSWORD_RESET_OTP": 10
}

#  5 attempts, then a new code is required.
OTP_MAX_ATTEMPTS = 5

SUPPORTED_PURPOSES = {
    "EMAIL_VERIFICATION",
    "EMAIL_LOGIN",
    "PASSWORD_RESET_OTP"
}



# GENERATE OTP

def generate_otp() -> str:
    return f"{secrets.randbelow(1000000):06d}" #cryptographic method to genratae rn pads it to six digits



# HASH OTP


def hash_otp(otp: str, purpose: str, email: str) -> str:

    message = f"{purpose}:{email.lower()}:{otp}".encode("utf-8") # to store the hash version so that nobody can reverse it

    return hmac.new(settings.SECRET_KEY.encode("utf-8"),message,hashlib.sha256).hexdigest()


# VERIFY OTP HASH


def verify_otp_hash(entered_otp: str,stored_hash: str,purpose: str,email: str) -> bool:

    expected_hash = hash_otp(entered_otp,purpose,email)

    return hmac.compare_digest(expected_hash,stored_hash)



# CREATE OTP CHALLENGE

def create_otp_challenge(
    db: Session,
    email: str,
    purpose: str,
    user_id=None
):

    email = email.lower().strip()

    if purpose not in SUPPORTED_PURPOSES:
        raise ValueError("Unsupported OTP purpose.")

    now = datetime.now(timezone.utc)

    try:
        # Invalidate previous unused OTP challenges.
        db.query(AuthChallenge).filter(
            AuthChallenge.email == email,
            AuthChallenge.purpose == purpose,
            AuthChallenge.consumed_at.is_(None),
            AuthChallenge.invalidated_at.is_(None)
        ).update(
            {"invalidated_at": now},
            synchronize_session=False
        )

        otp = generate_otp()
        expiry_minutes = OTP_EXPIRY_MINUTES.get(purpose)

        if expiry_minutes is None:
            raise ValueError("Unsupported OTP purpose.")
        challenge = AuthChallenge(
            user_id=user_id,
            email=email,
            purpose=purpose,
            code_hash=hash_otp(otp, purpose, email),
            token_hash=None,
            expires_at=now + timedelta(
                minutes=expiry_minutes
            ),
            attempt_count=0,
            max_attempts=OTP_MAX_ATTEMPTS
        )

        db.add(challenge)
        db.commit()
        db.refresh(challenge)

        return otp, challenge

    except Exception:
        db.rollback()
        raise


# VERIFY OTP CHALLENGE
def verify_otp_challenge(
    db: Session,
    email: str,
    purpose: str,
    entered_otp: str
):
    if purpose not in SUPPORTED_PURPOSES:
        raise ValueError("Unsupported OTP purpose.")
    email = email.lower().strip()

    now = datetime.now(timezone.utc)

    challenge = db.query(AuthChallenge).filter(
        AuthChallenge.email == email,
        AuthChallenge.purpose == purpose,
        AuthChallenge.consumed_at.is_(None),
        AuthChallenge.invalidated_at.is_(None)
    ).order_by(
        AuthChallenge.created_at.desc()
    ).with_for_update().first()

    if not challenge:
        raise ValueError("Invalid or expired OTP.")

    if challenge.expires_at <= now:
        challenge.invalidated_at = now
        db.commit()
        raise ValueError("OTP has expired.")

    if challenge.attempt_count >= challenge.max_attempts:
        challenge.invalidated_at = now
        db.commit()
        raise ValueError("Maximum OTP attempts exceeded.")

    challenge.attempt_count += 1

    is_valid = verify_otp_hash(
        entered_otp,
        challenge.code_hash,
        purpose,
        email
    )

    if not is_valid:
        if challenge.attempt_count >= challenge.max_attempts:
            challenge.invalidated_at = now

        db.commit()
        raise ValueError("Invalid OTP.")

    challenge.consumed_at = now

    db.commit()

    return challenge
