
import uuid

from datetime import datetime

from sqlalchemy import (
    DateTime,
    ForeignKeyConstraint,
    UniqueConstraint,
    Index,
    func
)

from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class LinkShare(Base):

    __tablename__ = "link_shares"

    __table_args__ = (

        # A link can be shared with the same user only once.
        UniqueConstraint(
            "link_id",
            "user_id",
            "tenant_id",
            name="uq_link_share_link_user_tenant"
        ),

        # The shared link must belong to the same tenant.
        ForeignKeyConstraint(
            ["link_id", "tenant_id"],
            ["links.id", "links.tenant_id"],
            ondelete="CASCADE",
            name="fk_link_share_link_tenant"
        ),

        # The recipient must belong to the same tenant.
        ForeignKeyConstraint(
            ["user_id", "tenant_id"],
            ["users.id", "users.tenant_id"],
            ondelete="CASCADE",
            name="fk_link_share_user_tenant"
        ),

        # The user granting access must belong to the same tenant.
        ForeignKeyConstraint(
            ["shared_by", "tenant_id"],
            ["users.id", "users.tenant_id"],
            ondelete="RESTRICT",
            name="fk_link_share_shared_by_tenant"
        ),

        Index(
            "ix_link_shares_tenant_user",
            "tenant_id",
            "user_id"
        ),

        Index(
            "ix_link_shares_link_expiry",
            "link_id",
            "expires_at"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    link_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False
    )

    shared_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now()
    )
