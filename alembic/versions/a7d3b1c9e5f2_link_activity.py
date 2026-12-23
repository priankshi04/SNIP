"""link activity history (Roles screens C4 / M3: "Activity")

Revision ID: a7d3b1c9e5f2
Revises: f6c2a8d4e1b7

One append-only row per change to a link: created, destination changed, title
or tags changed, deleted, restored, owner changed, shared, share removed.
Who may read it is the same rule as "who may manage the link" (its owner, or
the Coordinator of its workspace): a Member looking at someone else's link
does not see its activity. Rows can be inserted by the acting user only and
can never be updated or deleted by the application role.
"""
from alembic import op

revision = "a7d3b1c9e5f2"
down_revision = "f6c2a8d4e1b7"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.current_tenant_id', true), '')::uuid"
USER = "NULLIF(current_setting('app.current_user_id', true), '')::uuid"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE public.link_activity (
            id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id  uuid NOT NULL REFERENCES public.tenants (id) ON DELETE CASCADE,
            link_id    uuid NOT NULL REFERENCES public.links (id) ON DELETE CASCADE,
            actor_id   uuid REFERENCES public.users (id) ON DELETE SET NULL,
            actor_name text NOT NULL,
            action     text NOT NULL,
            details    jsonb,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp()   -- not now(): rows of one transaction keep their order
        )
    """)
    op.execute("CREATE INDEX ix_link_activity_link_created ON public.link_activity (link_id, created_at DESC)")
    op.execute("ALTER TABLE public.link_activity ENABLE ROW LEVEL SECURITY")
    op.execute(f"""
        CREATE POLICY link_activity_select_policy
        ON public.link_activity FOR SELECT
        USING (tenant_id = {TENANT} AND public.can_manage_link(link_id))
    """)
    op.execute(f"""
        CREATE POLICY link_activity_insert_policy
        ON public.link_activity FOR INSERT
        WITH CHECK (tenant_id = {TENANT} AND actor_id = {USER})
    """)
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'snip_app') THEN
                GRANT SELECT, INSERT ON public.link_activity TO snip_app;
            END IF;
        END $$
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS public.link_activity")
