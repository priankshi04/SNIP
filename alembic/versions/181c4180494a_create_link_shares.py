
"""create link shares

Revision ID: 181c4180494a
Revises: c8c27b9fd5f6
Create Date: 2026-12-15 06:11:41.958975
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "181c4180494a"
down_revision: Union[str, Sequence[str], None] = "c8c27b9fd5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:

    # First, add the unique constraint required
    # by the composite foreign key.
    op.create_unique_constraint(
        "uq_link_id_tenant",
        "links",
        ["id", "tenant_id"]
    )

    # Create the link_shares table.
    op.create_table(
        "link_shares",

        sa.Column(
            "id",
            sa.UUID(),
            nullable=False
        ),

        sa.Column(
            "link_id",
            sa.UUID(),
            nullable=False
        ),

        sa.Column(
            "user_id",
            sa.UUID(),
            nullable=False
        ),

        sa.Column(
            "shared_by",
            sa.UUID(),
            nullable=False
        ),

        sa.Column(
            "tenant_id",
            sa.UUID(),
            nullable=False
        ),

        sa.Column(
            "expires_at",
            sa.DateTime(timezone=True),
            nullable=False
        ),

        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False
        ),

        sa.ForeignKeyConstraint(
            ["link_id", "tenant_id"],
            ["links.id", "links.tenant_id"],
            name="fk_link_share_link_tenant",
            ondelete="CASCADE"
        ),

        sa.ForeignKeyConstraint(
            ["shared_by", "tenant_id"],
            ["users.id", "users.tenant_id"],
            name="fk_link_share_shared_by_tenant",
            ondelete="RESTRICT"
        ),

        sa.ForeignKeyConstraint(
            ["user_id", "tenant_id"],
            ["users.id", "users.tenant_id"],
            name="fk_link_share_user_tenant",
            ondelete="CASCADE"
        ),

        sa.PrimaryKeyConstraint("id"),

        sa.UniqueConstraint(
            "link_id",
            "user_id",
            "tenant_id",
            name="uq_link_share_link_user_tenant"
        )
    )

    # Indexes for efficient sharing lookups.
    op.create_index(
        "ix_link_shares_link_expiry",
        "link_shares",
        ["link_id", "expires_at"]
    )

    op.create_index(
        "ix_link_shares_tenant_user",
        "link_shares",
        ["tenant_id", "user_id"]
    )


def downgrade() -> None:

    # Drop dependent table first.
    op.drop_table("link_shares")

    # Then remove the referenced unique constraint.
    op.drop_constraint(
        "uq_link_id_tenant",
        "links",
        type_="unique"
    )
