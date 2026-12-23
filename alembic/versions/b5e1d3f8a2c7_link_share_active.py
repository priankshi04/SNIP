"""link_share_active(): is this share still worth a "ends tomorrow" notice? (FR-DJ2)

Revision ID: b5e1d3f8a2c7
Revises: a4d9c2e7b1f6

The delayed ``share.expiring`` message waits up to 30 days. When it comes due, the delay worker (no signed-in person,
row-level security on) asks this narrow SECURITY DEFINER function one yes/no question about ONE share: does it still exist,
with the end date the message was written for, still in the future, on a live link, for an active Viewer? A share that was
removed, re-dated, expired, or whose link was deleted gets no notice.
"""
from alembic import op

revision = "b5e1d3f8a2c7"
down_revision = "a4d9c2e7b1f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION public.link_share_active(p_share_id uuid, p_expires_at timestamptz)
        RETURNS boolean
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            SELECT EXISTS (
                SELECT 1
                FROM public.link_shares s
                JOIN public.links l ON l.id = s.link_id AND l.tenant_id = s.tenant_id
                JOIN public.users u ON u.id = s.user_id AND u.tenant_id = s.tenant_id
                WHERE s.id = p_share_id
                  AND abs(extract(epoch FROM (s.expires_at - p_expires_at))) < 1
                  AND s.expires_at > now()
                  AND l.deleted_at IS NULL
                  AND u.status = 'ACTIVE'
            );
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION public.link_share_active(uuid, timestamptz) FROM PUBLIC")
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'snip_app') THEN
                GRANT EXECUTE ON FUNCTION public.link_share_active(uuid, timestamptz) TO snip_app;
            END IF;
        END $$
    """)


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS public.link_share_active(uuid, timestamptz)")
