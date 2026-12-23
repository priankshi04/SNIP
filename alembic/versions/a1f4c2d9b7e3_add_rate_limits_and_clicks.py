"""add rate_limits and clicks tables

Revision ID: a1f4c2d9b7e3
Revises: e545fe75d3f7

(Postgres rate limiter)- (click recording, FRR5).

* ``rate_limits(key, window_start, hits)`` with PK (key, window_start) is the
  single counter table every limiter writes to (FRRL1, FRRL5). No RLS: keys
  are opaque ("ip:...", "email:...", "code:...", "user:...").
* ``clicks`` is tenant data, so it has row level security. Public redirects
  have no logged-in user, so rows are written through the SECURITY DEFINER
  function ``record_click`` which derives ``tenant_id`` from the link.
* ``lookup_public_link`` is extended with the link id and the owning company
  so the redirect and the "+" preview page need one query only.
"""
from alembic import op

revision = "a1f4c2d9b7e3"
down_revision = "e545fe75d3f7"
branch_labels = None
depends_on = None


def upgrade() -> None:

    # rate_limits

    op.execute("""
        CREATE TABLE public.rate_limits (
            key          text        NOT NULL,
            window_start timestamptz NOT NULL,
            hits         integer     NOT NULL DEFAULT 0,
            PRIMARY KEY (key, window_start)
        )
    """)
    op.execute("""
        CREATE INDEX ix_rate_limits_window_start
        ON public.rate_limits (window_start)
    """)


    # clicks
    op.execute("""
        CREATE TABLE public.clicks (
            id         bigserial   PRIMARY KEY,
            link_id    uuid        NOT NULL
                       REFERENCES public.links (id) ON DELETE CASCADE,
            tenant_id  uuid        NOT NULL,
            clicked_at timestamptz NOT NULL DEFAULT now(),
            referrer   text,
            device     text,
            ip_hash    text        NOT NULL,
            is_bot     boolean     NOT NULL DEFAULT false
        )
    """)
    op.execute("""
        CREATE INDEX ix_clicks_link_clicked_at
        ON public.clicks (link_id, clicked_at)
    """)
    op.execute("""
        CREATE INDEX ix_clicks_tenant_clicked_at
        ON public.clicks (tenant_id, clicked_at)
    """)
    op.execute("ALTER TABLE public.clicks ENABLE ROW LEVEL SECURITY")

    # Whoever can read the link can read its click stats; the links policies
    # (workspace member / owning coordinator / shared viewer) apply inside the
    # sub-select because it runs as the invoking user.
    op.execute("""
        CREATE POLICY clicks_select_policy
        ON public.clicks
        FOR SELECT
        USING (
            tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
            AND EXISTS (
                SELECT 1 FROM public.links l
                WHERE l.id = clicks.link_id
                  AND l.tenant_id = clicks.tenant_id
            )
        )
    """)


    # record_click: the only way the public redirect may insert a click
    op.execute("""
        CREATE OR REPLACE FUNCTION public.record_click(
            p_link_id  uuid,
            p_referrer text,
            p_device   text,
            p_ip_hash  text
        )
        RETURNS void
        LANGUAGE sql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            INSERT INTO public.clicks (link_id, tenant_id, referrer, device, ip_hash)
            SELECT l.id, l.tenant_id, p_referrer, p_device, p_ip_hash
            FROM public.links l
            WHERE l.id = p_link_id AND l.deleted_at IS NULL;
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION public.record_click(uuid, text, text, text) FROM PUBLIC")


    # richer public lookup (id + company for the preview page)

    op.execute("DROP FUNCTION IF EXISTS public.lookup_public_link(text)")
    op.execute("""
        CREATE FUNCTION public.lookup_public_link(p_short_code text)
        RETURNS TABLE (
            id              uuid,
            short_code      varchar(40),
            destination_url varchar(2048),
            deleted_at      timestamptz,
            company_name    varchar,
            email_domain    varchar
        )
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            SELECT l.id, l.short_code, l.destination_url, l.deleted_at,
                   t.name, t.email_domain
            FROM public.links AS l
            JOIN public.tenants AS t ON t.id = l.tenant_id
            WHERE l.short_code = p_short_code
            LIMIT 1;
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION public.lookup_public_link(text) FROM PUBLIC")


    # privileges for the application role
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'snip_app') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON public.rate_limits TO snip_app;
                GRANT SELECT ON public.clicks TO snip_app;
                GRANT EXECUTE ON FUNCTION public.lookup_public_link(text) TO snip_app;
                GRANT EXECUTE ON FUNCTION public.record_click(uuid, text, text, text) TO snip_app;
            END IF;
        END $$
    """)


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS public.record_click(uuid, text, text, text)")
    op.execute("DROP FUNCTION IF EXISTS public.lookup_public_link(text)")
    op.execute("""
        CREATE FUNCTION public.lookup_public_link(p_short_code text)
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
            SELECT l.short_code, l.destination_url, l.deleted_at
            FROM public.links AS l
            WHERE l.short_code = p_short_code
            LIMIT 1;
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION public.lookup_public_link(text) FROM PUBLIC")
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'snip_app') THEN
                GRANT EXECUTE ON FUNCTION public.lookup_public_link(text) TO snip_app;
            END IF;
        END $$
    """)
    op.execute("DROP TABLE IF EXISTS public.clicks")
    op.execute("DROP TABLE IF EXISTS public.rate_limits")
