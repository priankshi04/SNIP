"""messaging tables: processed_events (idempotency) and outbox

Revision ID: b8e4c2f7a1d3
Revises: a7d3b1c9e5f2

Internal tables used only by workers and the outbox relay. They hold no user
data a person could ask for through the API, so they have no row-level security;
the application role gets exactly the rights it needs and nothing else.

``audit_logs`` (the admin audit trail from Module 2) stays the audit table and is
made append-only by omission: it has no UPDATE or DELETE policy.
"""
from alembic import op

revision = "b8e4c2f7a1d3"
down_revision = "a7d3b1c9e5f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE public.processed_events (
            consumer     text        NOT NULL,
            event_id     text        NOT NULL,
            processed_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (consumer, event_id)
        )
    """)
    op.execute("""
        CREATE TABLE public.outbox (
            id           bigserial   PRIMARY KEY,
            event_id     text        NOT NULL UNIQUE,
            type         text        NOT NULL,
            payload      jsonb       NOT NULL,
            priority     integer,
            created_at   timestamptz NOT NULL DEFAULT now(),
            published_at timestamptz
        )
    """)
    op.execute("CREATE INDEX ix_outbox_unpublished ON public.outbox (id) WHERE published_at IS NULL")
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'snip_app') THEN
                GRANT SELECT, INSERT ON public.processed_events TO snip_app;
                GRANT SELECT, INSERT, UPDATE ON public.outbox TO snip_app;
                GRANT USAGE, SELECT ON SEQUENCE public.outbox_id_seq TO snip_app;
            END IF;
        END $$
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS public.outbox")
    op.execute("DROP TABLE IF EXISTS public.processed_events")
