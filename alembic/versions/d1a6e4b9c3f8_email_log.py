"""email_log: every send attempt of the email worker (FR-EM1, FR-EM4)

Revision ID: d1a6e4b9c3f8
Revises: c9f5d3a8b2e6

The worker (role SYSTEM) writes it; an Admin reads and retries the rows of their own company.
``payload`` keeps the original message only for mail that may be retried from the Email log
(invites, workspace invitations). Sign-in codes and reset/verification links are never stored here
(a failed code is not retried: the user asks for a new one, FR-EM6).
"""
from alembic import op

revision = "d1a6e4b9c3f8"
down_revision = "c9f5d3a8b2e6"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.current_tenant_id', true), '')::uuid"
ROLE = "current_setting('app.current_user_role', true)"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE public.email_log (
            id            bigserial   PRIMARY KEY,
            event_id      text        NOT NULL UNIQUE,
            tenant_id     uuid,
            recipient     text        NOT NULL,
            template      text        NOT NULL,
            priority      integer     NOT NULL DEFAULT 5,
            attempt       integer     NOT NULL DEFAULT 0,
            last_response text,
            next_try_at   timestamptz,
            status        text        NOT NULL DEFAULT 'queued'
                          CHECK (status IN ('queued', 'retrying', 'sent', 'failed')),
            sent_at       timestamptz,
            payload       jsonb,
            created_at    timestamptz NOT NULL DEFAULT now(),
            updated_at    timestamptz NOT NULL DEFAULT now()
        )
    """)
    op.execute("CREATE INDEX ix_email_log_tenant_created ON public.email_log (tenant_id, created_at DESC)")
    op.execute("CREATE INDEX ix_email_log_status ON public.email_log (status)")
    op.execute("ALTER TABLE public.email_log ENABLE ROW LEVEL SECURITY")
    op.execute(f"""
        CREATE POLICY email_log_worker_policy ON public.email_log FOR ALL
        USING ({ROLE} = 'SYSTEM') WITH CHECK ({ROLE} = 'SYSTEM')
    """)
    op.execute(f"""
        CREATE POLICY email_log_admin_select_policy ON public.email_log FOR SELECT
        USING ({ROLE} = 'ADMIN' AND tenant_id = {TENANT})
    """)
    op.execute(f"""
        CREATE POLICY email_log_admin_update_policy ON public.email_log FOR UPDATE
        USING ({ROLE} = 'ADMIN' AND tenant_id = {TENANT})
        WITH CHECK ({ROLE} = 'ADMIN' AND tenant_id = {TENANT})
    """)
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'snip_app') THEN
                GRANT SELECT, INSERT, UPDATE ON public.email_log TO snip_app;
                GRANT USAGE, SELECT ON SEQUENCE public.email_log_id_seq TO snip_app;
            END IF;
        END $$
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS public.email_log")
