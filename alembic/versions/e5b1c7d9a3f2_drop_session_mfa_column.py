"""drop user_sessions.mfa_verified_at (admin two-step verification removed)

Revision ID: e5b1c7d9a3f2
Revises: d4a8e2c6f1b9
Create Date: 2026-12-20
"""
from alembic import op

revision = "e5b1c7d9a3f2"
down_revision = "d4a8e2c6f1b9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE public.user_sessions DROP COLUMN IF EXISTS mfa_verified_at")


def downgrade() -> None:
    op.execute("ALTER TABLE public.user_sessions ADD COLUMN IF NOT EXISTS mfa_verified_at timestamptz")
