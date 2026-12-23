"""click pipeline (Module 4): clicks.event_id, record_clicks(jsonb), tenant in the public lookup

Revision ID: c9f5d3a8b2e6
Revises: b8e4c2f7a1d3

* ``clicks.event_id`` (the ULID of the ``click.recorded`` message) is unique, so a
  redelivered or replayed message can never add a second row (FR-ID1, AC15, AC16).
  Rows written before this migration have no event id; Postgres allows many NULLs
  in a unique index.
* ``record_clicks(jsonb)`` inserts a whole batch in ONE statement and skips events it has
  already stored. Like ``record_click`` it is SECURITY DEFINER, so the worker needs no
  rights on ``clicks`` beyond EXECUTE and tenant isolation (RLS) still protects reads.
* ``lookup_public_link`` also returns ``tenant_id`` so the redirect can put the company
  into the message envelope without another query.
"""
from alembic import op

revision = "c9f5d3a8b2e6"
down_revision = "b8e4c2f7a1d3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE public.clicks ADD COLUMN event_id text")
    op.execute("CREATE UNIQUE INDEX ux_clicks_event_id ON public.clicks (event_id)")

    op.execute("""
        CREATE FUNCTION public.record_clicks(p_events jsonb)
        RETURNS integer
        LANGUAGE sql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            WITH ins AS (
                INSERT INTO public.clicks (event_id, link_id, tenant_id, clicked_at, referrer, device, ip_hash)
                SELECT e->>'event_id', l.id, l.tenant_id,
                       COALESCE((e->>'clicked_at')::timestamptz, now()),
                       e->>'referrer', e->>'device', COALESCE(e->>'ip_hash', '')
                FROM jsonb_array_elements(p_events) AS e
                JOIN public.links AS l ON l.id = (e->>'link_id')::uuid
                ON CONFLICT (event_id) DO NOTHING
                RETURNING 1
            )
            SELECT count(*)::integer FROM ins;
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION public.record_clicks(jsonb) FROM PUBLIC")

    op.execute("DROP FUNCTION IF EXISTS public.lookup_public_link(text)")
    op.execute("""
        CREATE FUNCTION public.lookup_public_link(p_short_code text)
        RETURNS TABLE (
            id              uuid,
            short_code      varchar(40),
            destination_url varchar(2048),
            deleted_at      timestamptz,
            company_name    varchar,
            email_domain    varchar,
            tenant_id       uuid
        )
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            SELECT l.id, l.short_code, l.destination_url, l.deleted_at,
                   t.name, t.email_domain, l.tenant_id
            FROM public.links AS l
            JOIN public.tenants AS t ON t.id = l.tenant_id
            WHERE l.short_code = p_short_code
            LIMIT 1;
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION public.lookup_public_link(text) FROM PUBLIC")
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'snip_app') THEN
                GRANT EXECUTE ON FUNCTION public.record_clicks(jsonb) TO snip_app;
                GRANT EXECUTE ON FUNCTION public.lookup_public_link(text) TO snip_app;
            END IF;
        END $$
    """)


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS public.lookup_public_link(text)")
    op.execute("""
        CREATE FUNCTION public.lookup_public_link(p_short_code text)
        RETURNS TABLE (
            id uuid, short_code varchar(40), destination_url varchar(2048),
            deleted_at timestamptz, company_name varchar, email_domain varchar
        )
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
        AS $$
            SELECT l.id, l.short_code, l.destination_url, l.deleted_at, t.name, t.email_domain
            FROM public.links AS l JOIN public.tenants AS t ON t.id = l.tenant_id
            WHERE l.short_code = p_short_code LIMIT 1;
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION public.lookup_public_link(text) FROM PUBLIC")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'snip_app') THEN
                GRANT EXECUTE ON FUNCTION public.lookup_public_link(text) TO snip_app;
            END IF;
        END $$
    """)
    op.execute("DROP FUNCTION IF EXISTS public.record_clicks(jsonb)")
    op.execute("DROP INDEX IF EXISTS public.ux_clicks_event_id")
    op.execute("ALTER TABLE public.clicks DROP COLUMN IF EXISTS event_id")
