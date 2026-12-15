import bcrypt

from datetime import datetime, timedelta, timezone
from jose import jwt

from app.core.config import settings

# PASSWORD HASHING
def hash_password(password: str) -> str:

    password_bytes = password.encode("utf-8") #variable width encoding standard

    # bcrypt supports a maximum of 72 password bytes
    if len(password_bytes) > 72:
        raise ValueError("Password cannot exceed 72 UTF-8 bytes.")

    salt = bcrypt.gensalt(rounds=12) #to scramble 12 times

    hashed_password = bcrypt.hashpw(password_bytes,salt) #salt-to add random str in the password before scrambling

    return hashed_password.decode("utf-8")


# PASSWORD VERIFICATION
# now if the same user login , plain pass is hashed in the same way and both are matched
def verify_password(
    plain_password: str,
    hashed_password: str
) -> bool:

    password_bytes = plain_password.encode("utf-8")

    if len(password_bytes) > 72:
        return False

    try: #this function looks at hashed_password and pulls out the version (2b), the rounds (12),
        # and the original salt, and scramble the new pass compare it matches

        return bcrypt.checkpw(password_bytes,hashed_password.encode("utf-8"))
    except (ValueError, TypeError):
        return False


# JWT TOKEN GENERATION
def create_access_token(user, session_id: str) -> str:

    expires_at = datetime.now(timezone.utc) + timedelta(
        minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES
    )

    payload = {
        "sub": str(user.id),
        "tenant_id": str(user.tenant_id),
        "role": user.role,
        "session_id": str(session_id),
        "type": "access",
        "exp": expires_at
    }

    return jwt.encode(
        payload,
        settings.SECRET_KEY,
        algorithm=settings.ALGORITHM
    ) #bearer states the server that a JWT token is attached



# JWT TOKEN DECODING

def decode_token(token: str) -> dict: # to create temp sig using the header and sign passed in the token
    # also cheks the exp time that we put into the payload
    return jwt.decode(
        token,
        settings.SECRET_KEY,
        algorithms=[settings.ALGORITHM],
        options={"require_exp": True}
    )



# RESTRICTED PASSWORD SETUP TOKEN

def create_password_setup_token(user) -> str:
#to create a new password a temp access token is provided
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=15)

    payload = {
        "sub": str(user.id),
        "tenant_id": str(user.tenant_id),
        "type": "password_setup",
        "exp": expires_at
    }

    return jwt.encode(
        payload,
        settings.SECRET_KEY,
        algorithm=settings.ALGORITHM
    )
