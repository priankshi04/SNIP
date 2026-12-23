import uuid

from datetime import datetime

from sqlalchemy import (
    String,
    Text,
    Boolean,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    UniqueConstraint,
    CheckConstraint,
    Index,
    func
)

from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class Link(Base):

    __tablename__ = "links"

    __table_args__ = (

        UniqueConstraint(
            "id",
            "tenant_id",
            name="uq_link_id_tenant"
        ),

        # A short code must be globally unique.
        UniqueConstraint(
            "short_code",
            name="uq_link_short_code"
        ),

        # Ensure the workspace belongs to the same tenant.
        ForeignKeyConstraint(
            ["workspace_id", "tenant_id"],
            ["workspaces.id", "workspaces.tenant_id"],
            ondelete="CASCADE",
            name="fk_link_workspace_tenant"
        ),

        # Ensure the creator belongs to the same tenant.
        ForeignKeyConstraint(
            ["created_by", "tenant_id"],
            ["users.id", "users.tenant_id"],
            ondelete="RESTRICT",
            name="fk_link_creator_tenant"
        ),

        CheckConstraint(
            "length(short_code) BETWEEN 1 AND 40",
            name="ck_link_short_code_length"
        ),

        CheckConstraint(
            "destination_url LIKE 'http://%' "
            "OR destination_url LIKE 'https://%'",
            name="ck_link_destination_protocol"
        ),

        Index(
            "ix_link_tenant_workspace",
            "tenant_id",
            "workspace_id"
        ),

        Index(
            "ix_link_created_by",
            "created_by"
        ),

        Index(
            "ix_link_deleted_at",
            "deleted_at"
        ),
    )

    # Primary key
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    # Company ownership
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    # Workspace ownership
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False
    )

    # User who created the link
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False
    )

    # Original destination URL
    destination_url: Mapped[str] = mapped_column(
        String(2048),
        nullable=False
    )

    # Generated code or custom alias
    short_code: Mapped[str] = mapped_column(
        String(40),
        nullable=False
    )

    # Whether the user selected a custom alias
    is_custom_alias: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="false"
    )

    # Optional human title and tags (PRD FRL1)
    title: Mapped[str | None] = mapped_column(String(200), nullable=True)

    tags: Mapped[list[str]] = mapped_column(
        ARRAY(Text),
        nullable=False,
        default=list,
        server_default="{}"
    )

    # Soft deletion timestamp (= in Trash)
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )

    # Creation timestamp
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now()
    )

    # Last update timestamp
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now()
    )
