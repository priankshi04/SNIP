"""link title and tags, trash purge, admin two-step verification

Revision ID: d4a8e2c6f1b9
Revises: c3e9f1a7b2d4
Create Date: 2026-12-20

* ``links.title`` / ``links.tags`` (PRD FRL1, data model section).
* ``public.purge_trashed_links(days)`` - the clean-up job runs without a user,
  so it needs a SECURITY DEFINER function to erase links that have been in
  Trash for more than 30 days (FRL5, AC11). Clicks and shares cascade.
* ``user_sessions.mfa_verified_at`` - admin console is locked until the
  session has passed two-step verification (FRA2).
"""
from alembic import op

revision = "d4a8e2c6f1b9"
down_revision = "c3e9f1a7b2d4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE public.links ADD COLUMN title varchar(200)")
    op.execute(
        "ALTER TABLE public.links "
        "ADD COLUMN tags text[] NOT NULL DEFAULT '{}'::text[]"
    )
    op.execute("CREATE INDEX ix_links_tags ON public.links USING gin (tags)")

    op.execute("""
        CREATE OR REPLACE FUNCTION public.purge_trashed_links(p_days integer)
        RETURNS integer
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
        DECLARE
            removed integer;
        BEGIN
            DELETE FROM public.links
            WHERE deleted_at IS NOT NULL
              AND deleted_at < now() - make_interval(days => p_days);
            GET DIAGNOSTICS removed = ROW_COUNT;
            RETURN removed;
        END;
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION public.purge_trashed_links(integer) FROM PUBLIC")

    op.execute("ALTER TABLE public.user_sessions ADD COLUMN mfa_verified_at timestamptz")

    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'snip_app') THEN
                GRANT EXECUTE ON FUNCTION public.purge_trashed_links(integer) TO snip_app;
            END IF;
        END $$
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE public.user_sessions DROP COLUMN IF EXISTS mfa_verified_at")
    op.execute("DROP FUNCTION IF EXISTS public.purge_trashed_links(integer)")
    op.execute("DROP INDEX IF EXISTS public.ix_links_tags")
    op.execute("ALTER TABLE public.links DROP COLUMN IF EXISTS tags")
    op.execute("ALTER TABLE public.links DROP COLUMN IF EXISTS title")
