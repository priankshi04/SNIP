"""
Create a throwaway database for the scaling lab (PRD section 12): migrations,
the application role grants, one company, one coordinator, one workspace and
N links. It never touches the database named in .env - pass --db snip_load.

    python loadtest/prepare_db.py --db snip_load --links 200
"""
import argparse
import os
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse, urlunparse

import psycopg2
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def with_db(url: str, name: str, port: int | None = None) -> str:
    u = urlparse(url)._replace(path=f"/{name}")
    if port:                                           # the lab's own Postgres runs on another port
        u = u._replace(netloc=u.netloc.rsplit(":", 1)[0] + f":{port}")
    return urlunparse(u)


def dsn(url: str, dbname: str | None = None) -> dict:
    u = urlparse(url.replace("+psycopg2", ""))
    return dict(host=u.hostname, port=u.port, user=unquote(u.username),
                password=unquote(u.password), dbname=dbname or u.path.lstrip("/"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="snip_load")
    ap.add_argument("--links", type=int, default=200)
    ap.add_argument("--port", type=int, default=None, help="Postgres port (default: the one in .env)")
    args = ap.parse_args()

    env = dotenv_values(ROOT / ".env")
    original = urlparse(env["MIGRATION_DATABASE_URL"]).path.lstrip("/")
    if args.db == original:
        sys.exit(f"refusing to touch the main database '{original}'")

    mig = with_db(env["MIGRATION_DATABASE_URL"], args.db, args.port)
    os.environ["DATABASE_URL"] = with_db(env["DATABASE_URL"], args.db, args.port)
    os.environ["MIGRATION_DATABASE_URL"] = mig

    admin = psycopg2.connect(**dsn(mig, "postgres"))
    admin.autocommit = True
    cur = admin.cursor()
    cur.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE datname = %s AND pid <> pg_backend_pid()", (args.db,))
    cur.execute(f'DROP DATABASE IF EXISTS "{args.db}"')
    cur.execute(f'CREATE DATABASE "{args.db}"')
    admin.close()

    from alembic import command
    from alembic.config import Config

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    command.upgrade(cfg, "head")

    conn = psycopg2.connect(**dsn(mig))
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute("GRANT USAGE ON SCHEMA public TO snip_app")
    cur.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO snip_app")
    cur.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO snip_app")

    cur.execute("INSERT INTO tenants (id, email_domain, name) VALUES (gen_random_uuid(), 'loadco.in', 'Load Co') RETURNING id")
    tenant = cur.fetchone()[0]
    cur.execute("INSERT INTO users (id, tenant_id, full_name, email, role, status, is_email_verified) "
                "VALUES (gen_random_uuid(), %s, 'Load Coordinator', 'coord@loadco.in', 'COORDINATOR', 'ACTIVE', true) RETURNING id", (tenant,))
    user = cur.fetchone()[0]
    cur.execute("INSERT INTO workspaces (id, tenant_id, name, created_by) VALUES (gen_random_uuid(), %s, 'Load', %s) RETURNING id", (tenant, user))
    ws = cur.fetchone()[0]
    cur.execute(
        "INSERT INTO links (id, tenant_id, workspace_id, created_by, destination_url, short_code, is_custom_alias) "
        "SELECT gen_random_uuid(), %s, %s, %s, 'https://example.org/page/' || g, 'load' || lpad(g::text, 5, '0'), false "
        "FROM generate_series(1, %s) g",
        (tenant, ws, user, args.links),
    )
    cur.execute("INSERT INTO links (id, tenant_id, workspace_id, created_by, destination_url, short_code, is_custom_alias) "
                "VALUES (gen_random_uuid(), %s, %s, %s, 'https://example.org/hot', 'hot-link', true)", (tenant, ws, user))
    conn.close()
    print(f"database {args.db} ready: {args.links} links + 'hot-link'")


if __name__ == "__main__":
    main()
