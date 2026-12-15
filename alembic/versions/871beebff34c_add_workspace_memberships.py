
"""Add workspace memberships

Revision ID: a7c91e42f650
Revises: d38109852b77
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "a7c91e42f650"
down_revision = "d38109852b77"
branch_labels = None
depends_on = None


def upgrade():

    # 1. Add workspace metadata columns.
    op.add_column(
        "workspaces",
        sa.Column("description", sa.Text(), nullable=True)
    )

    op.add_column(
        "workspaces",
        sa.Column(
            "created_by",
            postgresql.UUID(as_uuid=True),
            nullable=True
        )
    )

    op.add_column(
        "workspaces",
        sa.Column(
            "archived_at",
            sa.DateTime(timezone=True),
            nullable=True
        )
    )

    # 2. Add creator foreign key and index.
    op.create_foreign_key(
        "workspaces_created_by_fkey",
        "workspaces",
        "users",
        ["created_by"],
        ["id"],
        ondelete="SET NULL"
    )

    op.create_index(
        "ix_workspaces_created_by",
        "workspaces",
        ["created_by"]
    )

    # 3. Add composite unique constraint to users.
    op.create_unique_constraint(
        "uq_user_id_tenant",
        "users",
        ["id", "tenant_id"]
    )

    # 4. Create workspace_members.
    op.create_table(
        "workspace_members",

        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            nullable=False
        ),

        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            nullable=False
        ),

        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            nullable=False
        ),

        sa.Column(
            "workspace_role",
            sa.String(length=20),
            nullable=False
        ),

        sa.Column(
            "added_by_user_id",
            postgresql.UUID(as_uuid=True),
            nullable=True
        ),

        sa.Column(
            "added_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False
        ),

        sa.PrimaryKeyConstraint(
            "workspace_id",
            "user_id",
            name="pk_workspace_members"
        ),

        sa.ForeignKeyConstraint(
            ["workspace_id", "tenant_id"],
            ["workspaces.id", "workspaces.tenant_id"],
            name="fk_workspace_member_workspace_tenant",
            ondelete="CASCADE"
        ),

        sa.ForeignKeyConstraint(
            ["user_id", "tenant_id"],
            ["users.id", "users.tenant_id"],
            name="fk_workspace_member_user_tenant",
            ondelete="CASCADE"
        ),

        sa.ForeignKeyConstraint(
            ["added_by_user_id"],
            ["users.id"],
            name="fk_workspace_member_added_by_user",
            ondelete="SET NULL"
        ),

        sa.CheckConstraint(
            "workspace_role IN ('MEMBER', 'VIEWER')",
            name="ck_workspace_member_role"
        )
    )

    # 5. Add membership lookup index.
    op.create_index(
        "ix_workspace_members_user_tenant",
        "workspace_members",
        ["user_id", "tenant_id"]
    )

    # 6. Remove the old single-workspace relationship.
    op.drop_constraint(
        "fk_user_workspace_tenant",
        "users",
        type_="foreignkey"
    )

    op.drop_column("users", "workspace_id")


def downgrade():

    # Refuse to silently discard workspace membership data.
    connection = op.get_bind()

    membership_count = connection.execute(
        sa.text("SELECT COUNT(*) FROM workspace_members")
    ).scalar_one()

    if membership_count > 0:
        raise RuntimeError(
            "Cannot downgrade: workspace_members contains records. "
            "Export or migrate memberships before downgrading."
        )

    # Restore the old workspace_id column as nullable.
    # It cannot safely be NOT NULL because users may have no workspace.
    op.add_column(
        "users",
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            nullable=True
        )
    )

    op.create_foreign_key(
        "fk_user_workspace_tenant",
        "users",
        "workspaces",
        ["workspace_id", "tenant_id"],
        ["id", "tenant_id"],
        ondelete="CASCADE"
    )

    op.drop_index(
        "ix_workspace_members_user_tenant",
        table_name="workspace_members"
    )

    op.drop_table("workspace_members")

    op.drop_constraint(
        "uq_user_id_tenant",
        "users",
        type_="unique"
    )

    op.drop_index(
        "ix_workspaces_created_by",
        table_name="workspaces"
    )

    op.drop_constraint(
        "workspaces_created_by_fkey",
        "workspaces",
        type_="foreignkey"
    )

    op.drop_column("workspaces", "archived_at")
    op.drop_column("workspaces", "created_by")
    op.drop_column("workspaces", "description")
