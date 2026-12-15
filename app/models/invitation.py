import uuid

from sqlalchemy import (DateTime,ForeignKey,String,func,Index)

from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class Invitation(Base):

    __tablename__ = "invitations"
    __table_args__ = (
        Index(
            "uq_invitations_token_hash",
            "token_hash",
            unique=True
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    # Legacy column retained temporarily for existing records.
    temp_password_hash: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True
    )

    # SHA-256 hash of the invitation token.
    token_hash: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True
    )

    expires_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True),
        nullable=False
    )

    used_at: Mapped[DateTime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )

    revoked_at: Mapped[DateTime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )

    revocation_reason: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True
    )

    created_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )
