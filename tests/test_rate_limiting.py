"""
PRD §11 rate limiting (FRRL1-FRRL5) and §9 click recording (FRR5-FRR7).
Also covers AC9 and AC10.
"""
import pytest

from conftest import PASSWORD, new_workspace


@pytest.fixture()
def hot_link(acme):
    coord = acme.add_user("arun", "COORDINATOR")
    ws = new_workspace(coord, "Diwali")
    r = coord["client"].post(
        "/links",
        json={
            "workspace_id": ws,
            "destination_url": "https://open.spotify.com/playlist/x",
            "custom_alias": "diwali-mix",
        },
    )
    assert r.status_code == 201
    return r.json()


@pytest.fixture()
def proxy_trusted(monkeypatch):
    """Treat the test client's socket peer as our own reverse proxy."""
    from app.core.config import settings
    monkeypatch.setattr(settings, "TRUSTED_PROXIES", "testclient")


def _hits(su, key_prefix):
    """Raw counters in Redis: {"ip:1.2.3.4": hits}, summed over the windows kept."""
    from app.core.redis_client import get_redis

    out: dict[str, int] = {}
    for full in get_redis().scan_iter(f"rl:{key_prefix}*"):
        key = full[len("rl:"):].rsplit(":", 1)[0]
        out[key] = out.get(key, 0) + int(get_redis().get(full))
    return dict(sorted(out.items()))



# AC10  The 301st redirect from one IP in a minute gets 429 with Retry-After;
#       a different IP still gets 302; the Redis counter shows 301.

class TestAC10RedirectLimit:
    def test_301st_request_from_one_ip_is_429_other_ip_still_302(
        self, hot_link, client, su, proxy_trusted
    ):
        a = {"X-Forwarded-For": "49.37.12.8"}
        b = {"X-Forwarded-For": "49.37.99.1"}

        for i in range(300):
            r = client.get("/diwali-mix", headers=a)
            assert r.status_code == 302, f"request {i + 1}"

        r = client.get("/diwali-mix", headers=a)
        assert r.status_code == 429
        assert 1 <= int(r.headers["retry-after"]) <= 60
        assert r.headers["ratelimit-limit"] == "300"
        assert r.headers["ratelimit-remaining"] == "0"

        assert client.get("/diwali-mix", headers=b).status_code == 302

        assert _hits(su, "ip:49.37.12.8")["ip:49.37.12.8"] == 301

    def test_success_responses_carry_ratelimit_headers(self, hot_link, client, proxy_trusted):
        r = client.get("/diwali-mix", headers={"X-Forwarded-For": "10.1.1.1"})
        assert r.status_code == 302
        assert r.headers["ratelimit-limit"] == "300"
        assert r.headers["ratelimit-remaining"] == "299"
        assert "retry-after" not in r.headers

    def test_per_code_limit_applies_across_all_ips(
        self, hot_link, client, monkeypatch, proxy_trusted
    ):
        from app.core.config import settings
        monkeypatch.setattr(settings, "RATE_LIMIT_REDIRECT_PER_CODE_PER_MIN", 5)
        codes = [client.get("/diwali-mix", headers={"X-Forwarded-For": f"10.0.0.{i}"}).status_code for i in range(1, 8)]
        assert codes[:5] == [302] * 5
        assert codes[5:] == [429, 429]

    def test_forwarded_for_is_ignored_unless_peer_is_our_proxy(self, hot_link, client, su):
        """FRRL2: a client cannot pick its own rate-limit key."""
        for i in range(3):
            client.get("/diwali-mix", headers={"X-Forwarded-For": f"1.2.3.{i}"})
        keys = [k for k in _hits(su, "ip:")]
        assert keys == ["ip:testclient"]

    def test_ipv6_is_limited_per_slash_64(self):
        from app.services.rate_limit_service import normalize_ip
        assert normalize_ip("2401:4900:1c2:3d4:aaaa:bbbb:cccc:dddd") == "2401:4900:1c2:3d4::/64"
        assert normalize_ip("2401:4900:1c2:3d4:1:2:3:4") == "2401:4900:1c2:3d4::/64"
        assert normalize_ip("49.37.12.8") == "49.37.12.8"
        assert normalize_ip("::ffff:49.37.12.8") == "49.37.12.8"

    def test_unknown_codes_are_limited_too(self, client, proxy_trusted, monkeypatch):
        from app.core.config import settings
        monkeypatch.setattr(settings, "RATE_LIMIT_REDIRECT_PER_IP_PER_MIN", 3)
        h = {"X-Forwarded-For": "7.7.7.7"}
        assert [client.get(f"/nope{i}", headers=h).status_code for i in range(5)] == [404, 404, 404, 429, 429]

    def test_one_place_holds_every_kind_of_key(self, hot_link, acme, client, su):
        client.get("/diwali-mix")
        client.post("/auth/login", json={"email": acme.admin_email, "password": PASSWORD})
        acme.admin.get("/auth/me")
        prefixes = {k.split(":")[0] for k in _hits(su, "")}
        assert {"ip", "code", "auth-ip", "auth-email", "user"} <= prefixes



# Fail-open / fail-closed

class TestLimiterFailureModes:
    @pytest.fixture()
    def broken_limiter(self, monkeypatch):
        import app.services.rate_limit_service as rl

        class Boom:
            def pipeline(self, *a, **k):
                raise RuntimeError("redis timed out")

            def __getattr__(self, name):
                raise RuntimeError("redis timed out")

        monkeypatch.setattr(rl, "get_redis", lambda: Boom())
        monkeypatch.setattr("app.services.link_cache.get_redis", lambda: Boom())

    def test_redirects_fail_open(self, hot_link, client, broken_limiter):
        r = client.get("/diwali-mix")
        assert r.status_code == 302
        assert r.headers["location"] == "https://open.spotify.com/playlist/x"

    def test_auth_endpoints_fail_closed(self, acme, client, broken_limiter):
        r = client.post("/auth/login", json={"email": acme.admin_email, "password": PASSWORD})
        assert r.status_code == 503
        r = client.post("/auth/otp/request", json={"email": acme.admin_email})
        assert r.status_code == 503

    def test_authenticated_api_fails_open(self, acme, broken_limiter):
        assert acme.admin.get("/auth/me").status_code == 200



# Auth endpoints: 5 / 15 min per e-mail, 20 / 15 min per IP, generic message

class TestAuthRateLimits:
    def test_sixth_attempt_for_one_email_is_429_with_generic_message(self, acme, client):
        member = acme.add_user("meena", "MEMBER")      # fresh e-mail, no attempts yet
        for _ in range(5):
            r = client.post("/auth/login", json={"email": member["email"], "password": "Wrong#Pass12345"})
            assert r.status_code == 401
        r = client.post("/auth/login", json={"email": member["email"], "password": PASSWORD})
        assert r.status_code == 429                       # even the right password
        assert "retry-after" in r.headers
        assert "account" not in r.json()["detail"].lower()
        assert member["email"] not in r.text

    def test_signup_does_not_use_up_the_sign_in_allowance(self, acme, client, su):
        # acme fixture already did sign-up + verify + one login for the admin
        h = _hits(su, "auth-email:")
        assert h == {f"auth-email:{acme.admin_email}": 1}

    def test_limit_does_not_reveal_whether_the_email_exists(self, client):
        for _ in range(5):
            client.post("/auth/login", json={"email": "ghost@acme.in", "password": "x"})
        r = client.post("/auth/login", json={"email": "ghost@acme.in", "password": "x"})
        assert r.status_code == 429  # same behaviour for an unknown email

    def test_other_emails_are_unaffected_until_the_ip_limit(self, acme, client):
        for _ in range(5):
            client.post("/auth/login", json={"email": "ghost@acme.in", "password": "x"})
        r = client.post("/auth/login", json={"email": "other@acme.in", "password": "x"})
        assert r.status_code == 401

    def test_ip_limit_is_20(self, client):
        statuses = [
            client.post("/auth/login", json={"email": f"user{i}@acme.in", "password": "x"}).status_code
            for i in range(22)
        ]
        assert statuses[:20] == [401] * 20
        assert statuses[20:] == [429, 429]

    def test_otp_request_and_forgot_password_share_the_same_protection(self, acme, client):
        member = acme.add_user("meena", "MEMBER")
        for _ in range(5):
            assert client.post("/auth/otp/request", json={"email": member["email"]}).status_code == 200
        assert client.post("/auth/otp/request", json={"email": member["email"]}).status_code == 429
        for _ in range(5):
            client.post("/auth/password/forgot/otp", json={"email": "ghost@acme.in"})
        assert client.post("/auth/password/forgot/otp", json={"email": "ghost@acme.in"}).status_code == 429

    def test_counters_are_in_redis_not_in_process_memory(self, acme, client, su):
        client.post("/auth/login", json={"email": acme.admin_email, "password": "x"})
        h = _hits(su, "auth-email:")
        assert h == {f"auth-email:{acme.admin_email}": 2}


class TestAuthenticatedApiLimit:
    def test_user_limit_is_per_user(self, acme, monkeypatch):
        from app.core.config import settings
        monkeypatch.setattr(settings, "RATE_LIMIT_API_PER_USER_PER_MIN", 4)
        member = acme.add_user("meena", "MEMBER")
        other = acme.add_user("ravi", "MEMBER")
        results = [member["client"].get("/auth/me") for _ in range(6)]
        codes = [r.status_code for r in results]
        assert codes[:4] == [200] * 4 and codes[4:] == [429, 429]
        assert "retry-after" in results[-1].headers
        assert results[0].headers["ratelimit-limit"] == "4"
        assert other["client"].get("/auth/me").status_code == 200


class TestSlidingWindow:
    """The estimate weights the previous window by how much of it is still inside the last minute."""

    def test_previous_window_still_counts_then_fades(self, monkeypatch):
        import app.services.rate_limit_service as rl

        clock = {"t": 6000.0}                       # exactly at a window boundary
        monkeypatch.setattr(rl.time, "time", lambda: clock["t"])
        limit = [rl.Limit("ip:9.9.9.9", 10, 60)]

        for _ in range(10):
            assert rl.check_limits(limit, fail_open=False).allowed

        clock["t"] = 6060.0 + 6                      # 10% into the next window: 90% of the old one counts
        r = rl.check_limits(limit, fail_open=False)
        assert r.hits == 1 + 9 and r.allowed         # 1 new + floor(10 * 0.9)
        r = rl.check_limits(limit, fail_open=False)
        assert r.hits == 2 + 9 and not r.allowed     # 11 > 10: a fixed window would still allow 9 more here

        clock["t"] = 6060.0 + 54                     # 90% in: only 10% of the old window counts
        assert rl.check_limits(limit, fail_open=False).allowed

    def test_counter_keys_expire_by_themselves(self):
        from app.core.redis_client import get_redis
        import app.services.rate_limit_service as rl

        rl.check_limits([rl.Limit("ip:5.5.5.5", 5, 60)], fail_open=False)
        keys = list(get_redis().scan_iter("rl:ip:5.5.5.5:*"))
        assert len(keys) == 1 and 0 < get_redis().ttl(keys[0]) <= 120


def _forget_cache():
    from app.core.redis_client import get_redis
    get_redis().delete(*get_redis().keys("link:*") or ["link:none"])


def _cached(r, code):
    import json
    return json.loads(r.get(f"link:{code}"))


class TestLinkCache:
    def test_redirect_is_served_from_redis_after_the_first_hit(self, hot_link, client, su):
        from app.core.redis_client import get_redis

        assert client.get("/diwali-mix").status_code == 302
        assert get_redis().exists("link:diwali-mix") == 1
        # remove the row behind the cache's back: the cached copy still answers
        cur = su.cursor()
        cur.execute("UPDATE links SET destination_url = 'https://changed.example/x' WHERE short_code = 'diwali-mix'")
        r = client.get("/diwali-mix")
        assert r.headers["location"] == "https://open.spotify.com/playlist/x"

    def test_editing_deleting_and_restoring_drop_the_cached_copy(self, acme, client):
        from app.core.redis_client import get_redis

        coord = acme.add_user("zoya", "COORDINATOR")
        ws = new_workspace(coord, "Cache")
        c = coord["client"]
        link = c.post("/links", json={"workspace_id": ws, "destination_url": "https://a.example/1",
                                      "custom_alias": "cache-me"}).json()

        assert client.get("/cache-me").headers["location"] == "https://a.example/1"
        assert get_redis().exists("link:cache-me") == 1

        assert c.patch(f"/links/{link['id']}", json={"destination_url": "https://b.example/2"}).status_code == 200
        assert _cached(get_redis(), "cache-me")["destination_url"] == "https://b.example/2"   # overwritten, not just dropped
        assert client.get("/cache-me").headers["location"] == "https://b.example/2"           # AC8

        assert c.delete(f"/links/{link['id']}").status_code in (200, 204)
        assert _cached(get_redis(), "cache-me")["deleted_at"] is not None
        assert client.get("/cache-me").status_code == 410
        assert c.post(f"/links/{link['id']}/restore").status_code == 200
        assert _cached(get_redis(), "cache-me")["deleted_at"] is None
        assert client.get("/cache-me").status_code == 302

    def test_creating_a_link_writes_postgres_first_then_redis(self, acme, su):
        from app.core.redis_client import get_redis

        coord = acme.add_user("yash", "COORDINATOR")
        ws = new_workspace(coord, "DualWrite")
        r = coord["client"].post("/links", json={"workspace_id": ws, "destination_url": "https://new.example/1",
                                                "custom_alias": "dual-write"})
        assert r.status_code == 201
        cur = su.cursor()
        cur.execute("SELECT destination_url FROM links WHERE short_code = 'dual-write'")
        assert cur.fetchone()[0] == "https://new.example/1"                       # Postgres has it
        cached = _cached(get_redis(), "dual-write")                               # and Redis, before any redirect
        assert cached["destination_url"] == "https://new.example/1" and cached["id"] == r.json()["id"]

    def test_if_redis_is_empty_postgres_still_answers_and_refills_it(self, hot_link, client):
        from app.core.redis_client import get_redis

        get_redis().flushdb()
        assert client.get("/diwali-mix").status_code == 302
        assert get_redis().exists("link:diwali-mix") == 1

    def test_unknown_codes_are_not_cached(self, client):
        from app.core.redis_client import get_redis

        assert client.get("/nothing-here").status_code == 404
        assert get_redis().exists("link:nothing-here") == 0

    def test_a_dead_cache_does_not_break_redirects(self, hot_link, client, monkeypatch):
        monkeypatch.setattr("app.services.link_cache.get_redis", lambda: (_ for _ in ()).throw(RuntimeError("down")))
        assert client.get("/diwali-mix").status_code == 302


class _DeadSession:
    """What a request sees while Postgres is down: any query fails like a refused connection."""

    def execute(self, *a, **k):
        from sqlalchemy.exc import OperationalError
        raise OperationalError("SELECT 1", {}, Exception("connection to server at localhost, port 5432 failed: refused"))

    def close(self):
        pass


def _dead_db():
    yield _DeadSession()


@pytest.fixture()
def postgres():
    """postgres.down() makes every query of the next requests fail; postgres.up() brings it back."""
    from app.database.connection import get_db
    from app.main import app

    class Switch:
        def down(self):
            app.dependency_overrides[get_db] = _dead_db

        def up(self):
            app.dependency_overrides.pop(get_db, None)

    yield Switch()
    app.dependency_overrides.pop(get_db, None)


class TestPostgresOutage:
    """Lab drill 1: after the 60 s cache expired, every miss during a Postgres outage became a 500."""

    def _expire_fresh_copy(self, code):
        from app.core.redis_client import get_redis
        get_redis().delete(f"link:{code}")

    def test_the_last_known_copy_is_kept_far_longer_than_the_fresh_one(self, hot_link, client):
        from app.core.config import settings
        from app.core.redis_client import get_redis

        assert client.get("/diwali-mix").status_code == 302
        r = get_redis()
        assert 0 < r.ttl("link:diwali-mix") <= settings.LINK_CACHE_SECONDS
        assert settings.LINK_CACHE_SECONDS < r.ttl("link:stale:diwali-mix") <= settings.LINK_STALE_SECONDS

    def test_an_expired_link_keeps_redirecting_while_postgres_is_down(self, hot_link, client, postgres):
        assert client.get("/diwali-mix").status_code == 302                       # looked up once while Postgres was up
        self._expire_fresh_copy("diwali-mix")                                     # the 60 s passed ...
        postgres.down()                                                           # ... and Postgres is gone
        for _ in range(3):
            r = client.get("/diwali-mix")
            assert r.status_code == 302 and r.headers["location"] == "https://open.spotify.com/playlist/x"

    def test_a_link_never_seen_gets_a_clean_503_not_a_500(self, hot_link, client, postgres):
        postgres.down()
        r = client.get("/never-looked-up")
        assert r.status_code == 503 and r.headers["retry-after"] == "30"
        assert "try again" in r.text.lower()

    def test_a_dead_postgres_does_not_hide_behind_a_404(self, hot_link, client, postgres):
        postgres.down()
        assert client.get("/never-looked-up").status_code != 404

    def test_a_deleted_link_still_shows_410_during_an_outage_if_it_was_known(self, acme, client, postgres):
        coord = acme.add_user("omar", "COORDINATOR")
        ws = new_workspace(coord, "Gone")
        c = coord["client"]
        link = c.post("/links", json={"workspace_id": ws, "destination_url": "https://a.example/1",
                                      "custom_alias": "gone-link"}).json()
        assert c.delete(f"/links/{link['id']}").status_code in (200, 204)
        self._expire_fresh_copy("gone-link")
        postgres.down()
        assert client.get("/gone-link").status_code == 410

    def test_when_postgres_is_back_the_fresh_copy_wins(self, hot_link, client, su, postgres):
        from app.core.redis_client import get_redis

        assert client.get("/diwali-mix").status_code == 302
        cur = su.cursor()
        cur.execute("UPDATE links SET destination_url = 'https://changed.example/x' WHERE short_code = 'diwali-mix'")
        self._expire_fresh_copy("diwali-mix")
        assert client.get("/diwali-mix").headers["location"] == "https://changed.example/x"      # Postgres, not the stale copy
        assert "changed.example" in get_redis().get("link:stale:diwali-mix")                      # and the stale copy is refreshed

    def test_edit_and_delete_overwrite_the_last_known_copy_too(self, acme, client):
        import json

        from app.core.redis_client import get_redis

        coord = acme.add_user("nila", "COORDINATOR")
        ws = new_workspace(coord, "Stale")
        c = coord["client"]
        link = c.post("/links", json={"workspace_id": ws, "destination_url": "https://a.example/1",
                                      "custom_alias": "stale-me"}).json()
        r = get_redis()
        assert json.loads(r.get("link:stale:stale-me"))["destination_url"] == "https://a.example/1"      # written on create
        assert c.patch(f"/links/{link['id']}", json={"destination_url": "https://b.example/2"}).status_code == 200
        assert json.loads(r.get("link:stale:stale-me"))["destination_url"] == "https://b.example/2"
        assert c.delete(f"/links/{link['id']}").status_code in (200, 204)
        assert json.loads(r.get("link:stale:stale-me"))["deleted_at"] is not None



# AC9 + clicks: every 302 has exactly one click row (bots / HEAD excluded)

class TestClicks:
    def _count(self, su):
        cur = su.cursor()
        cur.execute("SELECT count(*) FROM clicks")
        return cur.fetchone()[0]

    def test_every_302_has_exactly_one_click_row(self, hot_link, client, su, proxy_trusted):
        n = 25
        for i in range(n):
            r = client.get("/diwali-mix", headers={"X-Forwarded-For": f"10.0.{i}.1"})
            assert r.status_code == 302
        assert self._count(su) == n

    def test_click_row_has_link_referrer_device_and_hashed_ip(self, hot_link, client, su):
        client.get(
            "/diwali-mix",
            headers={
                "Referer": "https://www.instagram.com/some/page?x=1",
                "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Safari",
            },
        )
        cur = su.cursor()
        cur.execute("SELECT link_id::text, referrer, device, ip_hash, tenant_id::text FROM clicks")
        link_id, referrer, device, ip_hash, tenant_id = cur.fetchone()
        assert link_id == hot_link["id"] and tenant_id == hot_link["tenant_id"]
        assert referrer == "www.instagram.com"          # host only, no path / query
        assert device == "iOS"
        assert len(ip_hash) == 64 and "testclient" not in ip_hash

    @pytest.mark.parametrize(
        "ua",
        ["WhatsApp/2.23.20", "facebookexternalhit/1.1", "Slackbot-LinkExpanding 1.0",
         "Mozilla/5.0 (compatible; Twitterbot/1.0)", "TelegramBot (like TwitterBot)"],
    )
    def test_preview_bots_get_302_but_are_not_counted(self, hot_link, client, su, ua):
        r = client.get("/diwali-mix", headers={"User-Agent": ua})
        assert r.status_code == 302
        assert self._count(su) == 0

    def test_head_requests_are_not_counted(self, hot_link, client, su):
        assert client.head("/diwali-mix").status_code == 302
        assert self._count(su) == 0

    def test_preview_page_and_missing_links_are_not_counted(self, hot_link, client, su):
        client.get("/diwali-mix+")
        client.get("/missing")
        assert self._count(su) == 0

    def test_clicks_are_tenant_isolated_by_rls(self, hot_link, client, tenant_factory, su, app_conn):
        client.get("/diwali-mix")
        other = tenant_factory("globex.com")
        me = other.admin.get("/auth/me").json()
        cur = app_conn.cursor()
        cur.execute("SELECT set_config('app.current_tenant_id', %s, true)", (me["tenant_id"],))
        cur.execute("SELECT set_config('app.current_user_id', %s, true)", (me["user_id"],))
        cur.execute("SELECT set_config('app.current_user_role', 'ADMIN', true)")
        cur.execute("SELECT count(*) FROM clicks")
        assert cur.fetchone()[0] == 0

    def test_app_role_cannot_insert_clicks_directly(self, hot_link, app_conn):
        import psycopg2
        cur = app_conn.cursor()
        with pytest.raises(psycopg2.errors.InsufficientPrivilege):
            cur.execute(
                "INSERT INTO clicks (link_id, tenant_id, ip_hash) VALUES (%s, %s, 'x')",
                (hot_link["id"], hot_link["tenant_id"]),
            )



# Public pages

class TestPublicPages:
    def test_404_and_410_pages_are_html_and_never_cached(self, hot_link, client, su):
        r = client.get("/nothing-here")
        assert r.status_code == 404 and "text/html" in r.headers["content-type"]
        assert r.headers["cache-control"] == "no-store"

        su.cursor().execute("UPDATE links SET deleted_at = now()")
        _forget_cache()                       # the SQL above bypassed the app, so it could not refresh Redis
        r = client.get("/diwali-mix")
        assert r.status_code == 410 and "text/html" in r.headers["content-type"]
        assert r.headers["cache-control"] == "no-store"

    def test_deleted_link_is_not_counted(self, hot_link, client, su):
        su.cursor().execute("UPDATE links SET deleted_at = now()")
        _forget_cache()
        client.get("/diwali-mix")
        cur = su.cursor()
        cur.execute("SELECT count(*) FROM clicks")
        assert cur.fetchone()[0] == 0

    def test_preview_shows_destination_and_company_and_escapes_html(self, acme, client):
        coord = acme.add_user("arun", "COORDINATOR")
        ws = new_workspace(coord, "Diwali")
        coord["client"].post(
            "/links",
            json={"workspace_id": ws, "destination_url": "https://example.com/?q=<script>alert(1)</script>",
                  "custom_alias": "xss"},
        )
        r = client.get("/xss+")
        assert r.status_code == 200
        assert "<script>alert(1)</script>" not in r.text
        assert "Acme" in r.text and "@acme.in" in r.text

    def test_unknown_path_with_html_in_code_is_escaped(self, client):
        r = client.get("/%3Cscript%3Ealert(1)%3C%2Fscript%3E")
        assert r.status_code == 404
        assert "<script>alert(1)</script>" not in r.text
