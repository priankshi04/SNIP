
import uuid

from datetime import datetime

from sqlalchemy import (
    String,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    CheckConstraint,
    Index,
    PrimaryKeyConstraint,
    func
)

from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class WorkspaceMember(Base):

    __tablename__ = "workspace_members"

    __table_args__ = (

        # Workspace and tenant must match.
        PrimaryKeyConstraint(
            "workspace_id",
            "user_id",
            name="pk_workspace_members",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "tenant_id"],
            ["workspaces.id", "workspaces.tenant_id"],
            name="fk_workspace_member_workspace_tenant",
            ondelete="CASCADE"
        ),

        # User and tenant must match.
        ForeignKeyConstraint(
            ["user_id", "tenant_id"],
            ["users.id", "users.tenant_id"],
            name="fk_workspace_member_user_tenant",
            ondelete="CASCADE"
        ),

        # Only Member and Viewer are workspace roles.
        CheckConstraint(
            "workspace_role IN ('MEMBER', 'VIEWER')",
            name="ck_workspace_member_role"
        ),

        Index(
            "ix_workspace_members_user_tenant",
            "user_id",
            "tenant_id"
        ),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False
    )

    workspace_role: Mapped[str] = mapped_column(
        String(20),
        nullable=False
    )

    added_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL",name="fk_workspace_member_added_by_user",
        ),
        nullable=True,
    )

    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )
