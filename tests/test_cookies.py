"""
Phase J - browser sessions in HttpOnly cookies with CSRF protection (PRD section 20, Security).

The web client opts in with ``X-Snip-Client: web``; everything else keeps tokens in the body and ``Authorization: Bearer``.
"""
import pytest

from conftest import PASSWORD

WEB = {"X-Snip-Client": "web"}


@pytest.fixture()
def http_cookies(monkeypatch):
    """httpx only sends Secure cookies over https; the test client is http, so the flag is off for the tests that need the jar."""
    from app.core.config import settings
    monkeypatch.setattr(settings, "COOKIE_SECURE", False)


@pytest.fixture()
def web(make_client, acme, http_cookies):
    """A browser: signed in as the admin through the password login, tokens only in cookies."""
    c = make_client()
    c.headers.update(WEB)
    r = c.post("/auth/login", json={"email": acme.admin_email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return c


def set_cookies(response) -> dict[str, str]:
    """name -> the whole Set-Cookie line."""
    return {line.split("=", 1)[0]: line for line in response.headers.get_list("set-cookie")}


def csrf(c) -> dict:
    return {"X-CSRF-Token": c.cookies.get("snip_csrf")}


PREF = {"event_type": "link.shared", "in_app": True, "email": False}


class TestCookiesAreSet:
    def test_a_web_login_sets_three_cookies_and_keeps_the_tokens_out_of_the_body(self, make_client, acme):
        c = make_client()
        r = c.post("/auth/login", json={"email": acme.admin_email, "password": PASSWORD}, headers=WEB)
        assert r.status_code == 200
        body = r.json()
        assert body["access_token"] == "" and body["refresh_token"] == "" and body["token_type"] == "cookie"
        from app.core.config import settings
        lifetime = settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
        assert body["expires_in"] == lifetime
        cookies = set_cookies(r)
        assert set(cookies) == {"snip_access", "snip_refresh", "snip_csrf"}
        for name in ("snip_access", "snip_refresh"):
            line = cookies[name].lower()
            assert "httponly" in line and "samesite=lax" in line and "path=/" in line and "secure" in line   # Secure by default
        assert "httponly" not in cookies["snip_csrf"].lower()                       # the page must be able to read this one
        assert "samesite=lax" in cookies["snip_csrf"].lower() and "secure" in cookies["snip_csrf"].lower()
        assert f"max-age={lifetime}" in cookies["snip_access"].lower()
        assert "max-age=2592000" in cookies["snip_refresh"].lower()                 # 30 days

    def test_the_secure_flag_follows_the_setting(self, make_client, acme, http_cookies):
        r = make_client().post("/auth/login", json={"email": acme.admin_email, "password": PASSWORD}, headers=WEB)
        assert all("secure" not in line.lower() for line in r.headers.get_list("set-cookie"))

    def test_other_clients_still_get_tokens_in_the_body_and_no_cookies(self, make_client, acme):
        r = make_client().post("/auth/login", json={"email": acme.admin_email, "password": PASSWORD})
        assert r.json()["access_token"] and r.json()["refresh_token"] and r.json()["token_type"] == "bearer"
        assert r.headers.get_list("set-cookie") == []

    def test_accepting_an_invitation_also_signs_the_browser_in_with_cookies(self, make_client, acme):
        invite = acme.invite("kiran", "MEMBER")
        c = make_client()
        r = c.post("/invitations/accept", json={"token": invite["token"], "new_password": PASSWORD}, headers=WEB)
        assert r.status_code == 200 and r.json()["access_token"] == ""
        assert {"snip_access", "snip_refresh", "snip_csrf"} <= set(set_cookies(r))


class TestCookieAuthentication:
    def test_the_cookie_alone_authenticates_a_read(self, web, acme):
        r = web.get("/auth/me")
        assert r.status_code == 200 and r.json()["email"] == acme.admin_email

    def test_a_bearer_header_still_works_and_wins_over_a_cookie(self, web, acme, make_client):
        other = make_client()
        token = other.post("/auth/login", json={"email": acme.admin_email, "password": PASSWORD}).json()["access_token"]
        assert web.get("/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 200
        assert web.get("/auth/me", headers={"Authorization": "Bearer nonsense"}).status_code == 401

    def test_no_credentials_is_401_for_the_web_client_so_it_refreshes_and_403_for_others(self, make_client):
        assert make_client().get("/auth/me", headers=WEB).status_code == 401
        assert make_client().get("/auth/me").status_code == 403

    def test_a_garbage_access_cookie_is_401(self, make_client):
        c = make_client()
        c.cookies.set("snip_access", "not-a-token")
        assert c.get("/auth/me", headers=WEB).status_code == 401


class TestCsrf:
    def test_a_cookie_authenticated_change_without_the_token_is_refused(self, web):
        r = web.put("/notifications/preferences", json=PREF)
        assert r.status_code == 403 and "csrf" in r.json()["detail"].lower()

    def test_a_wrong_token_is_refused(self, web):
        assert web.put("/notifications/preferences", json=PREF, headers={"X-CSRF-Token": "x" * 43}).status_code == 403

    def test_a_header_without_the_cookie_is_refused(self, web):
        token = web.cookies.get("snip_csrf")
        web.cookies.delete("snip_csrf")
        assert web.put("/notifications/preferences", json=PREF, headers={"X-CSRF-Token": token}).status_code == 403

    def test_the_right_token_is_accepted_on_every_changing_method(self, web):
        assert web.put("/notifications/preferences", json=PREF, headers=csrf(web)).status_code == 200

    def test_reads_need_no_token(self, web):
        assert web.get("/notifications/preferences").status_code == 200

    def test_a_bearer_request_is_exempt_even_when_cookies_are_present(self, web, acme, make_client):
        token = make_client().post("/auth/login", json={"email": acme.admin_email, "password": PASSWORD}).json()["access_token"]
        r = web.put("/notifications/preferences", json=PREF, headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 200

    def test_the_token_is_new_for_every_login(self, make_client, acme):
        a = set_cookies(make_client().post("/auth/login", json={"email": acme.admin_email, "password": PASSWORD}, headers=WEB))
        b = set_cookies(make_client().post("/auth/login", json={"email": acme.admin_email, "password": PASSWORD}, headers=WEB))
        assert a["snip_csrf"].split(";")[0] != b["snip_csrf"].split(";")[0]


class TestRefresh:
    def test_refresh_uses_the_cookie_rotates_all_three_and_keeps_the_body_empty(self, web):
        old = {k: web.cookies.get(k) for k in ("snip_access", "snip_refresh", "snip_csrf")}
        r = web.post("/auth/refresh", headers=csrf(web))
        assert r.status_code == 200 and r.json()["access_token"] == "" and r.json()["refresh_token"] == ""
        assert set(set_cookies(r)) == {"snip_access", "snip_refresh", "snip_csrf"}
        assert web.cookies.get("snip_refresh") != old["snip_refresh"]
        assert web.get("/auth/me").status_code == 200

    def test_refresh_by_cookie_needs_the_csrf_token(self, web):
        assert web.post("/auth/refresh").status_code == 403

    def test_a_reused_refresh_token_ends_the_session_and_clears_the_cookies(self, web, make_client):
        old_refresh = web.cookies.get("snip_refresh")
        assert web.post("/auth/refresh", headers=csrf(web)).status_code == 200
        thief = make_client()
        thief.cookies.set("snip_refresh", old_refresh)
        thief.cookies.set("snip_csrf", "t" * 43)
        r = thief.post("/auth/refresh", headers={**WEB, "X-CSRF-Token": "t" * 43})
        assert r.status_code == 401
        assert all("max-age=0" in line.lower() for line in r.headers.get_list("set-cookie")) and len(r.headers.get_list("set-cookie")) == 3
        assert web.post("/auth/refresh", headers=csrf(web)).status_code == 401           # the whole session is gone

    def test_the_body_token_form_still_works_for_api_clients(self, make_client, acme):
        c = make_client()
        tokens = c.post("/auth/login", json={"email": acme.admin_email, "password": PASSWORD}).json()
        r = c.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
        assert r.status_code == 200 and r.json()["access_token"] and r.headers.get_list("set-cookie") == []

    def test_refresh_with_nothing_is_401(self, make_client):
        assert make_client().post("/auth/refresh", headers=WEB).status_code == 401


class TestLogout:
    def test_logout_deletes_the_cookies_and_ends_the_session_on_the_server(self, web, make_client):
        access, refresh = web.cookies.get("snip_access"), web.cookies.get("snip_refresh")
        r = web.post("/auth/logout", headers=csrf(web))
        assert r.status_code == 204
        lines = r.headers.get_list("set-cookie")
        assert len(lines) == 3 and all("max-age=0" in line.lower() for line in lines)
        # the tokens that were in the cookies are dead even if somebody copied them earlier
        other = make_client()
        assert other.get("/auth/me", headers={"Authorization": f"Bearer {access}"}).status_code == 401
        assert other.post("/auth/refresh", json={"refresh_token": refresh}).status_code == 401

    def test_logging_out_twice_or_when_signed_out_is_fine(self, web, make_client):
        headers = csrf(web)
        assert web.post("/auth/logout", headers=headers).status_code == 204
        assert make_client().post("/auth/logout", headers=WEB).status_code == 204

    def test_logout_by_cookie_needs_the_csrf_token(self, web):
        assert web.post("/auth/logout").status_code == 403
        assert web.get("/auth/me").status_code == 200                                    # still signed in

    def test_an_api_client_can_log_out_with_its_refresh_token(self, make_client, acme):
        c = make_client()
        tokens = c.post("/auth/login", json={"email": acme.admin_email, "password": PASSWORD}).json()
        assert c.post("/auth/logout", json={"refresh_token": tokens["refresh_token"]}).status_code == 204
        assert c.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]}).status_code == 401
