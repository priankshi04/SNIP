#google auth
import uuid

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    String,
    Uuid,
    UniqueConstraint,
    func
)

from app.database.base import Base


class ExternalIdentity(Base):
    __tablename__ = "external_identities"

    id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)

    user_id = Column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    provider = Column(String(30), nullable=False)

    provider_user_id = Column(String(255), nullable=False)

    email_at_provider = Column(String(255), nullable=True)

    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint(
            "provider",
            "provider_user_id",
            name="uq_external_identity_provider_user"
        ),
        UniqueConstraint(
            "user_id",
            "provider",
            name="uq_external_identity_user_provider"
        ),
    )
