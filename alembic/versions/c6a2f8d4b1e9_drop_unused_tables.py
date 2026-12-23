"""drop two tables nothing uses: email_verifications and user_authenticators

email_verifications: sign-up verification uses auth_challenges (hashed one-time codes); this table was never written.
user_authenticators: belonged to the admin two-step verification that was removed (see e5b1c7d9a3f2).
No application code reads or writes either table. Any rows they held (the dev database had 2 in each, leftovers of earlier
testing) are deleted by the upgrade; the downgrade recreates both tables EMPTY, it cannot restore rows.

Revision ID: c6a2f8d4b1e9
Revises: b5e1d3f8a2c7
"""
from alembic import op
import sqlalchemy as sa

revision = "c6a2f8d4b1e9"
down_revision = "b5e1d3f8a2c7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_index("ix_user_authenticators_user_id", table_name="user_authenticators")
    op.drop_table("user_authenticators")
    op.drop_index("ix_email_verifications_user_id", table_name="email_verifications")
    op.drop_table("email_verifications")


def downgrade() -> None:
    op.create_table(
        "email_verifications",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("token_hash", sa.String(length=255), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index("ix_email_verifications_user_id", "email_verifications", ["user_id"], unique=False)
    op.create_table(
        "user_authenticators",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("authenticator_type", sa.String(length=30), server_default="TOTP", nullable=False),
        sa.Column("secret_encrypted", sa.String(length=512), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_step", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "authenticator_type", name="uq_user_authenticator_type"),
    )
    op.create_index("ix_user_authenticators_user_id", "user_authenticators", ["user_id"], unique=False)
