"""
Shared pytest fixtures for the SNIP API.

* Uses a separate PostgreSQL database (``snip_test``) so development data
  is never touched. The database is dropped/recreated and migrated with
  Alembic once per test session.
* Emails are captured in memory (``outbox``) instead of going through SMTP.
* The FastAPI app is used *without* its lifespan, so RabbitMQ is not required.
* Rate limits and the link cache use a real Redis, database 15 (flushed per test).
"""
import os
import re
import sys
import uuid
from pathlib import Path
from urllib.parse import unquote, urlparse, urlunparse

import psycopg2
import pytest
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TEST_DB_NAME = "snip_test"


def _with_db(url: str, db_name: str) -> str:
    parts = urlparse(url)
    return urlunparse(parts._replace(path=f"/{db_name}"))


_env = dotenv_values(ROOT / ".env")
APP_URL = _with_db(_env["DATABASE_URL"], TEST_DB_NAME)
MIGRATION_URL = _with_db(_env["MIGRATION_DATABASE_URL"], TEST_DB_NAME)

# These must be set before ``app`` is imported anywhere.
os.environ["DATABASE_URL"] = APP_URL
os.environ["MIGRATION_DATABASE_URL"] = MIGRATION_URL
os.environ.setdefault("FRONTEND_URL", "http://localhost:3000")
# Redis database 15 is for tests only; it is flushed before every test.
os.environ["REDIS_DB"] = "15"
# Messaging tests use their own RabbitMQ virtual host; it is created on demand (see ``broker``).
os.environ["RABBITMQ_VHOST"] = "snip_test"
# Report files go to their own test bucket in the local MinIO (tests/test_reports.py empties it).
os.environ["MINIO_REPORT_BUCKET"] = "snip-reports-test"


def _dsn(url: str, db_name: str | None = None) -> dict:
    u = urlparse(url.replace("+psycopg2", ""))
    return dict(
        host=u.hostname,
        port=u.port,
        user=unquote(u.username),
        password=unquote(u.password),
        dbname=db_name or u.path.lstrip("/"),
    )


def _superuser_conn(db_name: str | None = None):
    conn = psycopg2.connect(**_dsn(MIGRATION_URL, db_name))
    conn.autocommit = True
    return conn


@pytest.fixture(scope="session", autouse=True)
def _database():
    admin = _superuser_conn("postgres")
    cur = admin.cursor()
    cur.execute(
        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
        "WHERE datname = %s AND pid <> pg_backend_pid()",
        (TEST_DB_NAME,),
    )
    cur.execute(f'DROP DATABASE IF EXISTS "{TEST_DB_NAME}"')
    cur.execute(f'CREATE DATABASE "{TEST_DB_NAME}"')
    admin.close()

    from alembic import command
    from alembic.config import Config

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    command.upgrade(cfg, "head")

    # The application role needs table privileges on a fresh database.
    conn = _superuser_conn()
    cur = conn.cursor()
    cur.execute("GRANT USAGE ON SCHEMA public TO snip_app")
    cur.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO snip_app"
    )
    cur.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO snip_app")
    conn.close()
    yield


@pytest.fixture(autouse=True)
def _clean_redis():
    from app.core.redis_client import get_redis

    get_redis().flushdb()
    yield


@pytest.fixture(autouse=True)
def _clean_tables(_database):
    conn = _superuser_conn()
    cur = conn.cursor()
    cur.execute(
        "SELECT tablename FROM pg_tables "
        "WHERE schemaname = 'public' AND tablename <> 'alembic_version'"
    )
    tables = [r[0] for r in cur.fetchall()]
    if tables:
        cur.execute(
            "TRUNCATE " + ", ".join(f'"{t}"' for t in tables) + " RESTART IDENTITY CASCADE"
        )
    conn.close()
    yield


@pytest.fixture()
def su():
    """Superuser connection (bypasses RLS) for arranging / inspecting data."""
    conn = _superuser_conn()
    yield conn
    conn.close()


@pytest.fixture()
def app_conn():
    """Raw connection as the restricted ``snip_app`` role (RLS enforced)."""
    conn = psycopg2.connect(**_dsn(APP_URL))
    yield conn
    conn.rollback()
    conn.close()


class Outbox(list):
    def to(self, recipient: str):
        return [m for m in self if m["to"] == recipient.lower()]

    def last_to(self, recipient: str):
        msgs = self.to(recipient)
        assert msgs, f"no email sent to {recipient}"
        return msgs[-1]

    def last_otp(self, recipient: str) -> str:
        body = self.last_to(recipient)["body"]
        return re.search(r"\n(\d{6})\n", body).group(1)

    def last_link_token(self, recipient: str) -> str:
        body = self.last_to(recipient)["body"]
        return re.search(r"token=([A-Za-z0-9_\-%]+)", body).group(1)


@pytest.fixture()
def outbox(monkeypatch):
    box = Outbox()

    from app.services import email_service

    seen_ids: set[str] = set()

    def fake_enqueue(template, recipient, context, priority=None, company_id=None, event_id=None):
        # same templates the email worker renders, just captured instead of queued and sent;
        # like the real email worker, a repeated event_id is delivered once
        if event_id is not None:
            if event_id in seen_ids:
                return {}
            seen_ids.add(event_id)
        subject, body = email_service.render_email(template, recipient, context)
        box.append({"to": recipient.lower(), "subject": subject, "body": body,
                    "template": template, "priority": priority})
        return {}

    monkeypatch.setattr("app.services.email_service.enqueue_email", fake_enqueue)
    return box


@pytest.fixture()
def make_client():
    from fastapi.testclient import TestClient
    from app.main import app

    clients = []

    def _make():
        c = TestClient(app, follow_redirects=False)
        clients.append(c)
        return c

    yield _make
    for c in clients:
        c.close()


@pytest.fixture()
def client(make_client):
    return make_client()


PASSWORD = "Str0ng!Passw0rd#1"


class Tenant:
    """Small helper that builds a company with users through the real API."""

    def __init__(self, make_client, outbox, domain: str):
        self.make_client = make_client
        self.outbox = outbox
        self.domain = domain
        self.admin_email = f"admin@{domain}"
        self.admin = make_client()
        self.users: dict[str, dict] = {}

    def signup_admin(self):
        r = self.admin.post(
            "/auth/signup",
            json={
                "company_name": self.domain.split(".")[0].title(),
                "full_name": "Admin Person",
                "work_email": self.admin_email,
                "password": PASSWORD,
            },
        )
        assert r.status_code == 202, r.text
        r = self.admin.post(
            "/auth/verify-email",
            json={"email": self.admin_email, "otp": self.outbox.last_otp(self.admin_email)},
        )
        assert r.status_code == 200, r.text
        r = self.admin.post(
            "/auth/login", json={"email": self.admin_email, "password": PASSWORD}
        )
        assert r.status_code == 200, r.text
        self.admin.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
        return self

    def invite(self, name: str, role: str, expiry_hours: int = 24) -> dict:
        email = f"{name.lower()}@{self.domain}"
        r = self.admin.post(
            "/admin/users/invite",
            json={
                "full_name": name.title() + " Tester",
                "email": email,
                "role": role,
                "expiry_hours": expiry_hours,
            },
        )
        assert r.status_code == 201, r.text
        return {"email": email, "token": self.outbox.last_link_token(email), **r.json()}

    def accept(self, invite: dict, password: str = PASSWORD) -> dict:
        c = self.make_client()
        r = c.post("/invitations/verify", json={"token": invite["token"]})
        assert r.status_code == 200, r.text
        r = c.post(
            "/invitations/accept",
            json={"token": invite["token"], "new_password": password},
        )
        assert r.status_code == 200, r.text
        c.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
        user = {**invite, "client": c, "id": invite["user_id"]}
        self.users[invite["email"]] = user
        return user

    def add_user(self, name: str, role: str) -> dict:
        return self.accept(self.invite(name, role))


@pytest.fixture()
def tenant_factory(make_client, outbox):
    def _factory(domain: str = "acme.in") -> Tenant:
        return Tenant(make_client, outbox, domain).signup_admin()

    return _factory


@pytest.fixture()
def acme(tenant_factory):
    return tenant_factory("acme.in")


def new_workspace(coordinator: dict, name: str = "Diwali", members: list | None = None) -> str:
    c = coordinator["client"]
    r = c.post("/workspaces", json={"name": name, "description": "d"})
    assert r.status_code == 201, r.text
    ws_id = r.json()["id"]
    for user, role in members or []:
        r = c.post(
            f"/workspaces/{ws_id}/members",
            json={"email": user["email"], "workspace_role": role},
        )
        assert r.status_code == 201, r.text
    return ws_id


# --------------------------------------------------------------------------- #
# RabbitMQ (opt-in: only tests that ask for ``broker`` need a running broker)
# --------------------------------------------------------------------------- #
@pytest.fixture(scope="session")
def broker():
    """Create/clean the ``snip_test`` virtual host and declare the topology in it."""
    import httpx

    from app.core.config import settings

    base = f"http://{settings.RABBITMQ_HOST}:{settings.RABBITMQ_MGMT_PORT}/api"
    auth = (settings.RABBITMQ_USER, settings.RABBITMQ_PASSWORD)
    vhost = settings.RABBITMQ_VHOST
    with httpx.Client(auth=auth, timeout=10) as http:
        try:
            http.get(f"{base}/overview").raise_for_status()
        except Exception as exc:                      # pragma: no cover
            pytest.skip(f"RabbitMQ management API not reachable: {exc}")
        http.delete(f"{base}/vhosts/{vhost}")
        http.put(f"{base}/vhosts/{vhost}").raise_for_status()
        http.put(f"{base}/permissions/{vhost}/{settings.RABBITMQ_USER}",
                 json={"configure": ".*", "write": ".*", "read": ".*"}).raise_for_status()

    from app.messaging.celery_app import declare_all

    declare_all()
    yield {"base": base, "auth": auth, "vhost": vhost}


@pytest.fixture()
def clean_queues(broker):
    """Empty every queue before the test, so each test starts with an idle broker."""
    import httpx

    with httpx.Client(auth=broker["auth"], timeout=10) as http:
        queues = http.get(f"{broker['base']}/queues/{broker['vhost']}").json()
        for q in queues:
            http.delete(f"{broker['base']}/queues/{broker['vhost']}/{q['name']}/contents")
    yield broker


# --------------------------------------------------------------------------- #
# Clicks: by default the redirect's publish is replaced by an inline insert
# --------------------------------------------------------------------------- #
@pytest.fixture(autouse=True)
def _inline_clicks(request, monkeypatch):
    """
    The redirect publishes ``click.recorded`` to RabbitMQ and a worker inserts it. Most tests only
    care that the click ends up in ``clicks``, so they get the worker's insert (the same envelope,
    the same ``record_clicks`` function) done inline. Tests marked ``@pytest.mark.pipeline`` use the
    real broker, buffer and writer instead.
    """
    from app.messaging import click_publisher, events

    if "pipeline" in request.keywords:
        click_publisher.reset()
        yield
        click_publisher.reset()
        return

    from app.messaging.click_writer import insert_clicks

    def inline(envelope):
        insert_clicks([envelope])
        return "published"

    monkeypatch.setattr(click_publisher, "submit", inline)
    # events stay in the outbox table (tests read them there or hand them to the listeners directly)
    monkeypatch.setattr(events, "publish_pending", lambda: None)
    yield
