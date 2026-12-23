from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "e545fe75d3f7"
down_revision: Union[str, Sequence[str], None] = "e9d6a2b58b94"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "google_auth_codes",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "code_hash",
            name="uq_google_auth_codes_code_hash",
        ),
    )

    op.create_index(
        "ix_google_auth_codes_user_id",
        "google_auth_codes",
        ["user_id"],
    )

    op.create_index(
        "ix_google_auth_codes_expires_at",
        "google_auth_codes",
        ["expires_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_google_auth_codes_expires_at",
        table_name="google_auth_codes",
    )
    op.drop_index(
        "ix_google_auth_codes_user_id",
        table_name="google_auth_codes",
    )
    op.drop_table("google_auth_codes")