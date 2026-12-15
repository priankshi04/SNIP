"""add link share row level security

Revision ID: c7141aa87f59
Revises: 181c4180494a
"""

from typing import Sequence, Union

from alembic import op


revision: str = "c7141aa87f59"
down_revision: Union[str, Sequence[str], None] = "181c4180494a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:

    # Enable RLS on link_shares
    op.execute("""
        ALTER TABLE link_shares ENABLE ROW LEVEL SECURITY;
    """)

    # SELECT:
    # A user can see shares they received or created,
    # but only within their own tenant.
    op.execute("""
        CREATE POLICY link_shares_select_policy
        ON link_shares
        FOR SELECT
        USING (
            tenant_id = NULLIF(
                current_setting('app.current_tenant_id', true),
                ''
            )::uuid
            AND (
                user_id = NULLIF(
                    current_setting('app.current_user_id', true),
                    ''
                )::uuid
                OR
                shared_by = NULLIF(
                    current_setting('app.current_user_id', true),
                    ''
                )::uuid
            )
        );
    """)

    # INSERT:
    # Only Members and Coordinators can create shares.
    # The service must additionally validate link ownership
    # and recipient eligibility.
    op.execute("""
        CREATE POLICY link_shares_insert_policy
        ON link_shares
        FOR INSERT
        WITH CHECK (
            tenant_id = NULLIF(
                current_setting('app.current_tenant_id', true),
                ''
            )::uuid
            AND shared_by = NULLIF(
                current_setting('app.current_user_id', true),
                ''
            )::uuid
            AND current_setting('app.current_user_role', true)
                IN ('MEMBER', 'COORDINATOR')
        );
    """)

    # UPDATE:
    # Only the user who created the share can update it.
    op.execute("""
        CREATE POLICY link_shares_update_policy
        ON link_shares
        FOR UPDATE
        USING (
            tenant_id = NULLIF(
                current_setting('app.current_tenant_id', true),
                ''
            )::uuid
            AND shared_by = NULLIF(
                current_setting('app.current_user_id', true),
                ''
            )::uuid
        )
        WITH CHECK (
            tenant_id = NULLIF(
                current_setting('app.current_tenant_id', true),
                ''
            )::uuid
            AND shared_by = NULLIF(
                current_setting('app.current_user_id', true),
                ''
            )::uuid
        );
    """)

    # DELETE:
    # Only the user who created the share can remove it.
    op.execute("""
        CREATE POLICY link_shares_delete_policy
        ON link_shares
        FOR DELETE
        USING (
            tenant_id = NULLIF(
                current_setting('app.current_tenant_id', true),
                ''
            )::uuid
            AND shared_by = NULLIF(
                current_setting('app.current_user_id', true),
                ''
            )::uuid
        );
    """)

    # Additional SELECT policy on links:
    # A Viewer can access an individually shared link
    # without being a member of its workspace.
    #
    # This is an additional permissive policy.
    # It does not replace the existing links_select_policy.
    op.execute("""
        CREATE POLICY links_shared_viewer_select_policy
        ON links
        FOR SELECT
        USING (
            tenant_id = NULLIF(
                current_setting('app.current_tenant_id', true),
                ''
            )::uuid
            AND current_setting('app.current_user_role', true) = 'VIEWER'
            AND EXISTS (
                SELECT 1
                FROM link_shares ls
                WHERE ls.link_id = links.id
                  AND ls.tenant_id = links.tenant_id
                  AND ls.user_id = NULLIF(
                      current_setting('app.current_user_id', true),
                      ''
                  )::uuid
                  AND ls.expires_at > now()
            )
        );
    """)


def downgrade() -> None:

    op.execute("""
        DROP POLICY IF EXISTS links_shared_viewer_select_policy
        ON links;
    """)

    op.execute("""
        DROP POLICY IF EXISTS link_shares_delete_policy
        ON link_shares;
    """)

    op.execute("""
        DROP POLICY IF EXISTS link_shares_update_policy
        ON link_shares;
    """)

    op.execute("""
        DROP POLICY IF EXISTS link_shares_insert_policy
        ON link_shares;
    """)

    op.execute("""
        DROP POLICY IF EXISTS link_shares_select_policy
        ON link_shares;
    """)

    op.execute("""
        ALTER TABLE link_shares DISABLE ROW LEVEL SECURITY;
    """)