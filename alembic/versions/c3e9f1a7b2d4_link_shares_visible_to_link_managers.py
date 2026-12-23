"""let link managers see and remove every share on their links

Revision ID: c3e9f1a7b2d4
Revises: b7d3e5a1c9f2

a Viewer share can be granted by the link owner OR a Coordinator, and
"Who can see this link" lists all of them. The original policies only exposed
shares a user had made or received, so a Coordinator never saw a Member's
shares (and the owner never saw a Coordinator's), and could not remove them.

``links`` already has a policy that reads ``link_shares`` (shared Viewers), so a
``link_shares`` policy that reads ``links`` would recurse forever. The check is
therefore done by ``can_manage_link()``, a SECURITY DEFINER function that reads
``links`` without re-entering row level security. It still uses the caller's
tenant / user / role settings, so it cannot be used to peek across tenants.
"""
from alembic import op

revision = "c3e9f1a7b2d4"
down_revision = "b7d3e5a1c9f2"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.current_tenant_id', true), '')::uuid"


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION public.can_manage_link(p_link_id uuid)
        RETURNS boolean
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            SELECT EXISTS (
                SELECT 1
                FROM public.links l
                LEFT JOIN public.workspaces w
                       ON w.id = l.workspace_id AND w.tenant_id = l.tenant_id
                WHERE l.id = p_link_id
                  AND l.tenant_id =
                      NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
                  AND (
                      (current_setting('app.current_user_role', true) = 'COORDINATOR'
                       AND w.created_by =
                           NULLIF(current_setting('app.current_user_id', true), '')::uuid)
                      OR
                      (current_setting('app.current_user_role', true) = 'MEMBER'
                       AND l.created_by =
                           NULLIF(current_setting('app.current_user_id', true), '')::uuid)
                  )
            )
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION public.can_manage_link(uuid) FROM PUBLIC")
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'snip_app') THEN
                GRANT EXECUTE ON FUNCTION public.can_manage_link(uuid) TO snip_app;
            END IF;
        END $$
    """)

    # A Viewer who only holds a single-link share cannot read the workspace row
    # (RLS), but "Shared with me" shows which workspace the link belongs to.
    # Name only, and only for a link the caller currently has an unexpired share on.
    op.execute("""
        CREATE OR REPLACE FUNCTION public.shared_workspace_name(p_link_id uuid)
        RETURNS text
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            SELECT w.name
            FROM public.link_shares ls
            JOIN public.links l
              ON l.id = ls.link_id AND l.tenant_id = ls.tenant_id
            JOIN public.workspaces w
              ON w.id = l.workspace_id AND w.tenant_id = l.tenant_id
            WHERE ls.link_id = p_link_id
              AND ls.user_id =
                  NULLIF(current_setting('app.current_user_id', true), '')::uuid
              AND ls.tenant_id =
                  NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
              AND ls.expires_at > now()
            LIMIT 1
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION public.shared_workspace_name(uuid) FROM PUBLIC")
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'snip_app') THEN
                GRANT EXECUTE ON FUNCTION public.shared_workspace_name(uuid) TO snip_app;
            END IF;
        END $$
    """)

    op.execute(f"""
        CREATE POLICY link_shares_manager_select_policy
        ON public.link_shares FOR SELECT
        USING (tenant_id = {TENANT} AND public.can_manage_link(link_id))
    """)
    op.execute(f"""
        CREATE POLICY link_shares_manager_delete_policy
        ON public.link_shares FOR DELETE
        USING (tenant_id = {TENANT} AND public.can_manage_link(link_id))
    """)


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS link_shares_manager_delete_policy ON public.link_shares")
    op.execute("DROP POLICY IF EXISTS link_shares_manager_select_policy ON public.link_shares")
    op.execute("DROP FUNCTION IF EXISTS public.shared_workspace_name(uuid)")
    op.execute("DROP FUNCTION IF EXISTS public.can_manage_link(uuid)")
