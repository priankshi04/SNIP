import uuid

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    String,
    Uuid,
    BigInteger,
    UniqueConstraint,
    func
)

from app.database.base import Base
class UserAuthenticator(Base):
    __tablename__ = "user_authenticators"

    id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)

    user_id = Column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    authenticator_type = Column(
        String(30),
        nullable=False,
        default="TOTP",
        server_default="TOTP"
    )

    secret_encrypted = Column(String(512), nullable=False)

    confirmed_at = Column(DateTime(timezone=True), nullable=True)

    last_used_step = Column(BigInteger, nullable=True)

    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "authenticator_type",
            name="uq_user_authenticator_type"
        ),
    )

