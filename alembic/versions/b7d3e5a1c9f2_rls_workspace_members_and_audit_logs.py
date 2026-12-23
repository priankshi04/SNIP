"""row level security for workspace_members and audit_logs

Revision ID: b7d3e5a1c9f2
Revises: a1f4c2d9b7e3
"Isolation": role-aware RLS on every tenant table, proven by a
test that signs in as company B and must get zero rows from company A.

* workspace_members - any user of the tenant may read; only the Coordinator who
  owns the workspace may add / change / remove people (PRD matrix).
* audit_logs - Admins of the tenant may read; any code running with a tenant set
  may append; nobody may update or delete (no policy => denied).

``users`` is intentionally NOT covered: sign-in, OTP and password-reset must look
a person up by e-mail *before* a tenant is known.
"""
from alembic import op

revision = "b7d3e5a1c9f2"
down_revision = "a1f4c2d9b7e3"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.current_tenant_id', true), '')::uuid"
USER = "NULLIF(current_setting('app.current_user_id', true), '')::uuid"
ROLE = "current_setting('app.current_user_role', true)"

OWN_WORKSPACE = f"""
    {ROLE} = 'COORDINATOR'
    AND EXISTS (
        SELECT 1 FROM public.workspaces w
        WHERE w.id = workspace_members.workspace_id
          AND w.tenant_id = workspace_members.tenant_id
          AND w.created_by = {USER}
    )
"""


def upgrade() -> None:
    #  workspace_members
    op.execute("ALTER TABLE public.workspace_members ENABLE ROW LEVEL SECURITY")

    op.execute(f"""
        CREATE POLICY workspace_members_select_policy
        ON public.workspace_members FOR SELECT
        USING (tenant_id = {TENANT})
    """)
    op.execute(f"""
        CREATE POLICY workspace_members_insert_policy
        ON public.workspace_members FOR INSERT
        WITH CHECK (tenant_id = {TENANT} AND {OWN_WORKSPACE})
    """)
    op.execute(f"""
        CREATE POLICY workspace_members_update_policy
        ON public.workspace_members FOR UPDATE
        USING (tenant_id = {TENANT} AND {OWN_WORKSPACE})
        WITH CHECK (tenant_id = {TENANT} AND {OWN_WORKSPACE})
    """)
    op.execute(f"""
        CREATE POLICY workspace_members_delete_policy
        ON public.workspace_members FOR DELETE
        USING (tenant_id = {TENANT} AND {OWN_WORKSPACE})
    """)

    # audit_logs
    op.execute("ALTER TABLE public.audit_logs ENABLE ROW LEVEL SECURITY")

    op.execute(f"""
        CREATE POLICY audit_logs_select_policy
        ON public.audit_logs FOR SELECT
        USING (tenant_id = {TENANT} AND {ROLE} = 'ADMIN')
    """)
    op.execute(f"""
        CREATE POLICY audit_logs_insert_policy
        ON public.audit_logs FOR INSERT
        WITH CHECK (tenant_id = {TENANT})
    """)


def downgrade() -> None:
    for table, policies in (
        ("audit_logs", ("select", "insert")),
        ("workspace_members", ("select", "insert", "update", "delete")),
    ):
        for kind in policies:
            op.execute(f"DROP POLICY IF EXISTS {table}_{kind}_policy ON public.{table}")
        op.execute(f"ALTER TABLE public.{table} DISABLE ROW LEVEL SECURITY")
