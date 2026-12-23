"""drop the Postgres rate limiter table (counters now live in Redis)

Revision ID: f6c2a8d4e1b7
Revises: e5b1c7d9a3f2
Create Date: 2026-12-21
"""
from alembic import op

revision = "f6c2a8d4e1b7"
down_revision = "e5b1c7d9a3f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DROP TABLE IF EXISTS public.rate_limits")


def downgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS public.rate_limits (
            key          text        NOT NULL,
            window_start timestamptz NOT NULL,
            hits         integer     NOT NULL DEFAULT 0,
            PRIMARY KEY (key, window_start)
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_rate_limits_window_start ON public.rate_limits (window_start)")
