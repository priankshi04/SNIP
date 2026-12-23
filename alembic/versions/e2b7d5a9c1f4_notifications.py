"""notifications (in-app feed) and per-user notification preferences (FR-N1, FR-N2)

Revision ID: e2b7d5a9c1f4
Revises: d1a6e4b9c3f8

* ``notifications``: one row per person per event. ``UNIQUE (event_id, user_id)`` is a second guard (next to
  ``processed_events``) so the same event can never put two notifications in one feed (AC19).
* ``notification_prefs``: only the choices a user changed. Missing rows mean "use the default".
* Row-level security: a user reads and updates only their own rows; the notification worker (role SYSTEM) writes.
"""
from alembic import op

revision = "e2b7d5a9c1f4"
down_revision = "d1a6e4b9c3f8"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.current_tenant_id', true), '')::uuid"
USER = "NULLIF(current_setting('app.current_user_id', true), '')::uuid"
ROLE = "current_setting('app.current_user_role', true)"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE public.notifications (
            id         bigserial   PRIMARY KEY,
            tenant_id  uuid        NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
            user_id    uuid        NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
            event_id   text        NOT NULL,
            type       text        NOT NULL,
            title      text        NOT NULL,
            body       text,
            link       text,
            read_at    timestamptz,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (event_id, user_id)
        )
    """)
    op.execute("CREATE INDEX ix_notifications_user_created ON public.notifications (user_id, created_at DESC)")
    op.execute("CREATE INDEX ix_notifications_unread ON public.notifications (user_id) WHERE read_at IS NULL")
    op.execute("ALTER TABLE public.notifications ENABLE ROW LEVEL SECURITY")
    op.execute(f"""
        CREATE POLICY notifications_worker_policy ON public.notifications FOR ALL
        USING ({ROLE} = 'SYSTEM') WITH CHECK ({ROLE} = 'SYSTEM')
    """)
    op.execute(f"""
        CREATE POLICY notifications_owner_select_policy ON public.notifications FOR SELECT
        USING (user_id = {USER} AND tenant_id = {TENANT})
    """)
    op.execute(f"""
        CREATE POLICY notifications_owner_update_policy ON public.notifications FOR UPDATE
        USING (user_id = {USER} AND tenant_id = {TENANT})
        WITH CHECK (user_id = {USER} AND tenant_id = {TENANT})
    """)

    op.execute("""
        CREATE TABLE public.notification_prefs (
            user_id    uuid        NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
            event_type text        NOT NULL,
            in_app     boolean     NOT NULL,
            email      boolean     NOT NULL,
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (user_id, event_type)
        )
    """)
    op.execute("ALTER TABLE public.notification_prefs ENABLE ROW LEVEL SECURITY")
    op.execute(f"""
        CREATE POLICY notification_prefs_owner_policy ON public.notification_prefs FOR ALL
        USING (user_id = {USER}) WITH CHECK (user_id = {USER})
    """)
    op.execute(f"""
        CREATE POLICY notification_prefs_worker_policy ON public.notification_prefs FOR SELECT
        USING ({ROLE} = 'SYSTEM')
    """)
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'snip_app') THEN
                GRANT SELECT, INSERT, UPDATE ON public.notifications TO snip_app;
                GRANT USAGE, SELECT ON SEQUENCE public.notifications_id_seq TO snip_app;
                GRANT SELECT, INSERT, UPDATE ON public.notification_prefs TO snip_app;
            END IF;
        END $$
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS public.notification_prefs")
    op.execute("DROP TABLE IF EXISTS public.notifications")
