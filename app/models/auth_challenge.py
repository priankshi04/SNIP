import uuid

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    String,
    Integer,
    Uuid,
    CheckConstraint,
    Index,
    func
)

from app.database.base import Base


class AuthChallenge(Base):
    __tablename__ = "auth_challenges"

    id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)

    user_id = Column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
        index=True
    )

    email = Column(String(255), nullable=False, index=True)

    purpose = Column(String(40), nullable=False)

    code_hash = Column(String(128), nullable=True)

    token_hash = Column(String(128), nullable=True)

    expires_at = Column(DateTime(timezone=True), nullable=False)

    attempt_count = Column(Integer, nullable=False, default=0, server_default="0")

    max_attempts = Column(Integer, nullable=False, default=5, server_default="5")

    consumed_at = Column(DateTime(timezone=True), nullable=True)

    invalidated_at = Column(DateTime(timezone=True), nullable=True)

    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint(
            "purpose IN "
            "('EMAIL_VERIFICATION', 'EMAIL_LOGIN', "
            "'PASSWORD_RESET_OTP', 'PASSWORD_RESET_LINK')",
            name="ck_auth_challenge_purpose"
        ),
        CheckConstraint(
            "(code_hash IS NOT NULL AND token_hash IS NULL) OR "
            "(code_hash IS NULL AND token_hash IS NOT NULL)",
            name="ck_auth_challenge_one_credential"
        ),
        CheckConstraint(
            "attempt_count >= 0 AND max_attempts > 0",
            name="ck_auth_challenge_attempts"
        ),
        Index(
            "ix_auth_challenges_email_purpose",
            "email",
            "purpose",
            "created_at"
        ),
        Index("ix_auth_challenges_expiry", "expires_at"),
    )
