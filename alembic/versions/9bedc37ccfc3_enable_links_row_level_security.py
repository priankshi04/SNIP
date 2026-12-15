
from alembic import op


revision = "9bedc37ccfc3"
down_revision = "cc184d72d4ff"
branch_labels = None
depends_on = None


def upgrade():

    # 1. SELECT policy:
    # Members and Viewers can see links in assigned workspaces.
    # Coordinators can see links in workspaces they created.

    op.execute("""
        CREATE POLICY links_select_policy
        ON public.links
        FOR SELECT
        USING (
            tenant_id =
                NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
            AND (
                (
                    current_setting('app.current_user_role', true) = 'COORDINATOR'
                    AND EXISTS (
                        SELECT 1
                        FROM public.workspaces w
                        WHERE w.id = links.workspace_id
                          AND w.tenant_id = links.tenant_id
                          AND w.created_by =
                              NULLIF(current_setting('app.current_user_id', true), '')::uuid
                    )
                )
                OR
                (
                    current_setting('app.current_user_role', true)
                    IN ('MEMBER', 'VIEWER')
                    AND EXISTS (
                        SELECT 1
                        FROM public.workspace_members wm
                        WHERE wm.workspace_id = links.workspace_id
                          AND wm.tenant_id = links.tenant_id
                          AND wm.user_id =
                              NULLIF(current_setting('app.current_user_id', true), '')::uuid
                          AND wm.workspace_role =
                              current_setting('app.current_user_role', true)
                    )
                )
            )
        )
    """)

    # 2. INSERT policy:
    # Members must be assigned to the workspace.
    # Coordinators must own the workspace.
    # Both must create the link as themselves.

    op.execute("""
        CREATE POLICY links_insert_policy
        ON public.links
        FOR INSERT
        WITH CHECK (
            tenant_id =
                NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
            AND created_by =
                NULLIF(current_setting('app.current_user_id', true), '')::uuid
            AND (
                (
                    current_setting('app.current_user_role', true) = 'MEMBER'
                    AND EXISTS (
                        SELECT 1
                        FROM public.workspace_members wm
                        WHERE wm.workspace_id = links.workspace_id
                          AND wm.tenant_id = links.tenant_id
                          AND wm.user_id =
                              NULLIF(current_setting('app.current_user_id', true), '')::uuid
                          AND wm.workspace_role = 'MEMBER'
                    )
                )
                OR
                (
                    current_setting('app.current_user_role', true) = 'COORDINATOR'
                    AND EXISTS (
                        SELECT 1
                        FROM public.workspaces w
                        WHERE w.id = links.workspace_id
                          AND w.tenant_id = links.tenant_id
                          AND w.created_by =
                              NULLIF(current_setting('app.current_user_id', true), '')::uuid
                          AND w.archived_at IS NULL
                    )
                )
            )
        )
    """)

    # 3. UPDATE policy:
    # Members can update only their own links.
    # Coordinators can update links in their own workspaces.

    update_condition = """
        tenant_id =
            NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
        AND (
            (
                current_setting('app.current_user_role', true) = 'MEMBER'
                AND created_by =
                    NULLIF(current_setting('app.current_user_id', true), '')::uuid
                AND EXISTS (
                    SELECT 1
                    FROM public.workspace_members wm
                    WHERE wm.workspace_id = links.workspace_id
                      AND wm.tenant_id = links.tenant_id
                      AND wm.user_id =
                          NULLIF(current_setting('app.current_user_id', true), '')::uuid
                      AND wm.workspace_role = 'MEMBER'
                )
            )
            OR
            (
                current_setting('app.current_user_role', true) = 'COORDINATOR'
                AND EXISTS (
                    SELECT 1
                    FROM public.workspaces w
                    WHERE w.id = links.workspace_id
                      AND w.tenant_id = links.tenant_id
                      AND w.created_by =
                          NULLIF(current_setting('app.current_user_id', true), '')::uuid
                )
            )
        )
    """

    op.execute(f"""
        CREATE POLICY links_update_policy
        ON public.links
        FOR UPDATE
        USING ({update_condition})
        WITH CHECK ({update_condition})
    """)

    # 4. DELETE policy:
    # Members can delete only their own links.
    # Coordinators can delete links in their own workspaces.

    op.execute(f"""
        CREATE POLICY links_delete_policy
        ON public.links
        FOR DELETE
        USING ({update_condition})
    """)

    # 5. Public redirect lookup function.
    # The function returns only the fields needed by the redirect endpoint.

    op.execute("""
        CREATE OR REPLACE FUNCTION public.lookup_public_link(
            p_short_code text
        )
        RETURNS TABLE (
            short_code varchar(40),
            destination_url varchar(2048),
            deleted_at timestamptz
        )
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            SELECT
                l.short_code,
                l.destination_url,
                l.deleted_at
            FROM public.links AS l
            WHERE l.short_code = p_short_code
            LIMIT 1;
        $$
    """)

    # 6. Restrict function execution.
    op.execute("""
        REVOKE ALL ON FUNCTION public.lookup_public_link(text)
        FROM PUBLIC
    """)

    op.execute("""
        GRANT EXECUTE ON FUNCTION public.lookup_public_link(text)
        TO snip_app
    """)

    # 7. Enable RLS only on links.
    op.execute("""
        ALTER TABLE public.links
        ENABLE ROW LEVEL SECURITY
    """)


def downgrade():

    op.execute("""
        ALTER TABLE public.links
        DISABLE ROW LEVEL SECURITY
    """)

    op.execute("""
        DROP POLICY IF EXISTS links_select_policy
        ON public.links
    """)

    op.execute("""
        DROP POLICY IF EXISTS links_insert_policy
        ON public.links
    """)

    op.execute("""
        DROP POLICY IF EXISTS links_update_policy
        ON public.links
    """)

    op.execute("""
        DROP POLICY IF EXISTS links_delete_policy
        ON public.links
    """)

    op.execute("""
        DROP FUNCTION IF EXISTS public.lookup_public_link(text)
    """)
