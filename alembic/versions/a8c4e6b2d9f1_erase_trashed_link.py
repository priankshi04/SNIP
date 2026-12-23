"""erase_trashed_link: the delayed Trash erase (FR-DJ1, AC22)

``public.erase_trashed_link(link_id, deleted_at)`` erases ONE link, and only if it is still in the Trash
that the delayed message was scheduled for: the row must have exactly that ``deleted_at``. A restored link
has ``deleted_at`` NULL, and a link restored and deleted again has a newer ``deleted_at`` (it has its own
delayed message), so in both cases the call erases nothing. It returns the erased link's short code (the
caller drops the cached copy) or NULL. Clicks and shares cascade.

SECURITY DEFINER because the erase worker runs without a signed-in user (same reason as purge_trashed_links).

Revision ID: a8c4e6b2d9f1
Revises: c6a2f8d4b1e9
"""
from alembic import op

revision = "a8c4e6b2d9f1"
down_revision = "c6a2f8d4b1e9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION public.erase_trashed_link(p_link_id uuid, p_deleted_at timestamptz)
        RETURNS text
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
        DECLARE
            erased_code text;
        BEGIN
            DELETE FROM public.links
            WHERE id = p_link_id
              AND deleted_at IS NOT NULL
              AND deleted_at = p_deleted_at
            RETURNING short_code INTO erased_code;
            RETURN erased_code;
        END;
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION public.erase_trashed_link(uuid, timestamptz) FROM PUBLIC")
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'snip_app') THEN
                GRANT EXECUTE ON FUNCTION public.erase_trashed_link(uuid, timestamptz) TO snip_app;
            END IF;
        END $$
    """)


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS public.erase_trashed_link(uuid, timestamptz)")
