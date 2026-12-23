"""link_alert_info(): who owns a link, for the link.spike alert (FR-N4, section 7)

Revision ID: a4d9c2e7b1f6
Revises: f3c8a1d7e5b9

The notification worker runs with no signed-in person, and ``links`` is protected by row-level security. This narrow
SECURITY DEFINER function hands it exactly what an alert needs for ONE link id - the owner, the short code and the
title - and nothing else, the same way ``lookup_public_link`` serves the redirect.
"""
from alembic import op

revision = "a4d9c2e7b1f6"
down_revision = "f3c8a1d7e5b9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION public.link_alert_info(p_link_id uuid)
        RETURNS TABLE (owner_id uuid, tenant_id uuid, short_code text, title text)
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            SELECT l.created_by, l.tenant_id, l.short_code::text, l.title::text
            FROM public.links AS l
            WHERE l.id = p_link_id
            LIMIT 1;
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION public.link_alert_info(uuid) FROM PUBLIC")
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'snip_app') THEN
                GRANT EXECUTE ON FUNCTION public.link_alert_info(uuid) TO snip_app;
            END IF;
        END $$
    """)


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS public.link_alert_info(uuid)")
