"""reports and scheduled reports (FR-RP1 .. FR-RP7)

Revision ID: f3c8a1d7e5b9
Revises: e2b7d5a9c1f4

* ``reports``: one row per request. The API inserts it as ``queued`` and the report worker moves it through
  ``running`` (with a progress percentage) to ``ready`` or ``failed``. A person only ever sees their own rows.
* ``report_schedules``: "Repeat every Monday 08:00" (FR-RP6). The scheduler job turns a due schedule into an
  ordinary ``reports`` row plus the same queue message, so the worker cannot tell the difference.
* Row-level security: owner reads/inserts their own; the worker and scheduler (role SYSTEM) do everything else.
"""
from alembic import op

revision = "f3c8a1d7e5b9"
down_revision = "e2b7d5a9c1f4"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.current_tenant_id', true), '')::uuid"
USER = "NULLIF(current_setting('app.current_user_id', true), '')::uuid"
ROLE = "current_setting('app.current_user_role', true)"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE public.reports (
            id            uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id     uuid        NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
            requested_by  uuid        NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
            workspace_id  uuid        REFERENCES public.workspaces(id) ON DELETE SET NULL,
            kind          text        NOT NULL DEFAULT 'analytics' CHECK (kind IN ('analytics', 'links_export')),
            range_start   date        NOT NULL,
            range_end     date        NOT NULL,
            format        text        NOT NULL CHECK (format IN ('pdf', 'csv')),
            email_me      boolean     NOT NULL DEFAULT false,
            status        text        NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'ready', 'failed')),
            progress      integer     NOT NULL DEFAULT 0 CHECK (progress BETWEEN 0 AND 100),
            attempt       integer     NOT NULL DEFAULT 0,
            file_key      text,
            file_name     text,
            file_size     bigint,
            expires_at    timestamptz,
            error         text,
            schedule_id   uuid,
            created_at    timestamptz NOT NULL DEFAULT now(),
            updated_at    timestamptz NOT NULL DEFAULT now(),
            finished_at   timestamptz,
            CHECK (range_end >= range_start)
        )
    """)
    op.execute("CREATE INDEX ix_reports_user_created ON public.reports (requested_by, created_at DESC)")
    op.execute("CREATE INDEX ix_reports_expiry ON public.reports (expires_at) WHERE file_key IS NOT NULL")
    op.execute("ALTER TABLE public.reports ENABLE ROW LEVEL SECURITY")
    op.execute(f"""
        CREATE POLICY reports_worker_policy ON public.reports FOR ALL
        USING ({ROLE} = 'SYSTEM') WITH CHECK ({ROLE} = 'SYSTEM')
    """)
    op.execute(f"""
        CREATE POLICY reports_owner_select_policy ON public.reports FOR SELECT
        USING (requested_by = {USER} AND tenant_id = {TENANT})
    """)
    op.execute(f"""
        CREATE POLICY reports_owner_insert_policy ON public.reports FOR INSERT
        WITH CHECK (requested_by = {USER} AND tenant_id = {TENANT})
    """)

    op.execute("""
        CREATE TABLE public.report_schedules (
            id            uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id     uuid        NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
            user_id       uuid        NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
            workspace_id  uuid        REFERENCES public.workspaces(id) ON DELETE CASCADE,
            format        text        NOT NULL CHECK (format IN ('pdf', 'csv')),
            range_days    integer     NOT NULL CHECK (range_days BETWEEN 1 AND 366),
            weekday       integer     NOT NULL CHECK (weekday BETWEEN 0 AND 6),
            hour          integer     NOT NULL CHECK (hour BETWEEN 0 AND 23),
            minute        integer     NOT NULL CHECK (minute BETWEEN 0 AND 59),
            email_me      boolean     NOT NULL DEFAULT false,
            last_run_on   date,
            created_at    timestamptz NOT NULL DEFAULT now()
        )
    """)
    op.execute("ALTER TABLE public.report_schedules ENABLE ROW LEVEL SECURITY")
    op.execute(f"""
        CREATE POLICY report_schedules_owner_policy ON public.report_schedules FOR ALL
        USING (user_id = {USER} AND tenant_id = {TENANT}) WITH CHECK (user_id = {USER} AND tenant_id = {TENANT})
    """)
    op.execute(f"""
        CREATE POLICY report_schedules_worker_policy ON public.report_schedules FOR ALL
        USING ({ROLE} = 'SYSTEM') WITH CHECK ({ROLE} = 'SYSTEM')
    """)
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'snip_app') THEN
                GRANT SELECT, INSERT, UPDATE ON public.reports TO snip_app;
                GRANT SELECT, INSERT, UPDATE, DELETE ON public.report_schedules TO snip_app;
            END IF;
        END $$
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS public.report_schedules")
    op.execute("DROP TABLE IF EXISTS public.reports")
