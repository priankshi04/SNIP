"""
Each test maps one-to-one to an AC and is named after it.
"""
from datetime import datetime, timedelta, timezone

import pytest

from conftest import PASSWORD, new_workspace



# AC1  Signing up with @gmail.com is refused; a domain that already has a
#      company shows the "ask your admin" message.

class TestAC1Signup:
    def _signup(self, client, email):
        return client.post(
            "/auth/signup",
            json={
                "company_name": "Some Company",
                "full_name": "Some Person",
                "work_email": email,
                "password": PASSWORD,
            },
        )

    @pytest.mark.parametrize(
        "email", ["someone@gmail.com", "x@outlook.com", "y@yahoo.com", "Z@GMAIL.COM"]
    )
    def test_public_email_domains_are_refused(self, client, outbox, email):
        r = self._signup(client, email)
        assert r.status_code in (400, 422)
        assert not outbox, "no OTP may be sent for a refused sign-up"

    def test_new_company_domain_is_accepted(self, client, outbox):
        r = self._signup(client, "boss@acme.in")
        assert r.status_code == 202
        assert outbox.to("boss@acme.in")

    def test_existing_company_domain_says_ask_your_admin(self, client, outbox):
        assert self._signup(client, "boss@acme.in").status_code == 202
        r = self._signup(client, "someone.else@acme.in")
        assert r.status_code == 409
        detail = r.json()["detail"].lower()
        assert "admin" in detail and "invit" in detail

    def test_message_does_not_reveal_whether_email_exists(self, client, outbox):
        """Same body for an existing company whether or not that exact user exists."""
        self._signup(client, "boss@acme.in")
        same_user = self._signup(client, "boss@acme.in")
        other_user = self._signup(client, "other@acme.in")
        assert same_user.status_code == other_user.status_code == 409
        assert same_user.json() == other_user.json()



# AC2  A 6th wrong OTP invalidates the code; a code older than 10 min is refused.

class TestAC2Otp:
    EMAIL = "boss@acme.in"

    def _signup(self, client):
        r = client.post(
            "/auth/signup",
            json={
                "company_name": "Acme",
                "full_name": "Boss",
                "work_email": self.EMAIL,
                "password": PASSWORD,
            },
        )
        assert r.status_code == 202

    def _verify(self, client, code):
        return client.post("/auth/verify-email", json={"email": self.EMAIL, "otp": code})

    def test_wrong_codes_exhaust_attempts_and_correct_code_is_then_refused(
        self, client, outbox
    ):
        self._signup(client)
        good = outbox.last_otp(self.EMAIL)
        bad = "000000" if good != "000000" else "111111"

        for attempt in range(1, 6):
            r = self._verify(client, bad)
            assert r.status_code == 400, f"attempt {attempt}"

        # Attempt 6: even the correct code no longer works.
        r = self._verify(client, good)
        assert r.status_code == 400

    def test_new_code_is_required_after_exhaustion_and_works(self, client, outbox):
        self._signup(client)
        good = outbox.last_otp(self.EMAIL)
        bad = "000000" if good != "000000" else "111111"
        for _ in range(5):
            self._verify(client, bad)
        assert self._verify(client, good).status_code == 400

        r = client.post("/auth/resend-verification-otp", json={"email": self.EMAIL})
        assert r.status_code == 200
        fresh = outbox.last_otp(self.EMAIL)
        assert self._verify(client, fresh).status_code == 200

    def test_code_older_than_ten_minutes_is_refused(self, client, outbox, su):
        self._signup(client)
        code = outbox.last_otp(self.EMAIL)
        # "Frozen clock": move the code's lifetime into the past by 11 minutes.
        cur = su.cursor()
        cur.execute(
            "UPDATE auth_challenges SET created_at = now() - interval '11 minutes', "
            "expires_at = now() - interval '1 minute' WHERE email = %s",
            (self.EMAIL,),
        )
        assert self._verify(client, code).status_code == 400

    def test_signup_code_lives_exactly_ten_minutes(self, client, outbox, su):
        self._signup(client)
        cur = su.cursor()
        cur.execute(
            "SELECT extract(epoch FROM (expires_at - created_at)) FROM auth_challenges "
            "WHERE email = %s",
            (self.EMAIL,),
        )
        assert round(cur.fetchone()[0]) == 600

    def test_sign_in_code_also_lives_ten_minutes_and_allows_five_tries(
        self, acme, client, outbox, su
    ):
        r = client.post("/auth/otp/request", json={"email": acme.admin_email})
        assert r.status_code == 200
        cur = su.cursor()
        cur.execute(
            "SELECT extract(epoch FROM (expires_at - created_at)), max_attempts "
            "FROM auth_challenges WHERE email = %s AND purpose = 'EMAIL_LOGIN'",
            (acme.admin_email,),
        )
        seconds, max_attempts = cur.fetchone()
        assert round(seconds) == 600
        assert max_attempts == 5



# AC3  After Resend the first invite shows "already replaced"; the new one
#      works once, then shows "already used".

class TestAC3InviteResend:
    def test_replaced_then_used(self, acme, make_client, outbox):
        invite = acme.invite("meena", "MEMBER")
        first_token = invite["token"]

        r = acme.admin.post(
            f"/admin/users/invitations/{invite['invitation_id']}/regenerate",
            json={"expiry_hours": 48},
        )
        assert r.status_code == 200, r.text
        second_token = outbox.last_link_token(invite["email"])
        assert second_token != first_token

        anon = make_client()
        r = anon.post("/invitations/verify", json={"token": first_token})
        assert r.status_code == 410
        assert "replaced" in r.json()["detail"].lower()

        r = anon.post("/invitations/verify", json={"token": second_token})
        assert r.status_code == 200
        r = anon.post(
            "/invitations/accept",
            json={"token": second_token, "new_password": PASSWORD},
        )
        assert r.status_code == 200
        assert "access_token" in r.json()

        r = anon.post("/invitations/verify", json={"token": second_token})
        assert r.status_code == 410
        assert "used" in r.json()["detail"].lower()

    def test_invite_links_are_stored_hashed(self, acme, su):
        invite = acme.invite("meena", "MEMBER")
        cur = su.cursor()
        cur.execute("SELECT token_hash FROM invitations")
        stored = [r[0] for r in cur.fetchall()]
        assert invite["token"] not in stored
        assert all(len(h) == 64 for h in stored)

    def test_resend_is_limited_to_five_per_day(self, acme, outbox):
        invite = acme.invite("meena", "MEMBER")
        inv_id = invite["invitation_id"]
        for _ in range(5):
            r = acme.admin.post(
                f"/admin/users/invitations/{inv_id}/regenerate", json={"expiry_hours": 24}
            )
            assert r.status_code == 200, r.text
            inv_id = r.json()["invitation_id"]
        r = acme.admin.post(
            f"/admin/users/invitations/{inv_id}/regenerate", json={"expiry_hours": 24}
        )
        assert r.status_code == 429

    def test_revoked_invite_shows_cancelled_and_can_be_invited_again(
        self, acme, make_client, outbox
    ):
        invite = acme.invite("ravi", "MEMBER")
        r = acme.admin.post(f"/admin/users/invitations/{invite['invitation_id']}/revoke")
        assert r.status_code == 200
        anon = make_client()
        r = anon.post("/invitations/verify", json={"token": invite["token"]})
        assert r.status_code == 410
        assert "revoked" in r.json()["detail"].lower() or "cancel" in r.json()["detail"].lower()

        # "Invite again" starts a fresh invite for the same person.
        r = acme.admin.post(
            "/admin/users/invite",
            json={
                "full_name": "Ravi Tester",
                "email": invite["email"],
                "role": "MEMBER",
                "expiry_hours": 24,
            },
        )
        assert r.status_code == 201, r.text
        token = outbox.last_link_token(invite["email"])
        assert anon.post("/invitations/verify", json={"token": token}).status_code == 200

    def test_expired_invite_is_gone(self, acme, make_client, su):
        invite = acme.invite("joel", "VIEWER")
        su.cursor().execute("UPDATE invitations SET expires_at = now() - interval '1 hour'")
        r = make_client().post("/invitations/verify", json={"token": invite["token"]})
        assert r.status_code == 410
        assert "expired" in r.json()["detail"].lower()

    def test_invite_only_for_company_domain(self, acme):
        r = acme.admin.post(
            "/admin/users/invite",
            json={
                "full_name": "Wrong Domain",
                "email": "someone@other.com",
                "role": "MEMBER",
                "expiry_hours": 24,
            },
        )
        assert r.status_code in (400, 422)



# AC4  A disabled user's open session gets 401 on the next request.

class TestAC4Disable:
    def test_disabled_users_open_session_is_401(self, acme):
        member = acme.add_user("meena", "MEMBER")
        user_client = member["client"]
        assert user_client.get("/auth/me").status_code == 200

        r = acme.admin.patch(f"/admin/users/{member['id']}/disable")
        assert r.status_code == 200, r.text

        assert user_client.get("/auth/me").status_code == 401

    def test_disabled_user_cannot_refresh_or_sign_in(self, acme, make_client):
        member = acme.add_user("meena", "MEMBER")
        c = make_client()
        login = c.post("/auth/login", json={"email": member["email"], "password": PASSWORD})
        refresh = login.json()["refresh_token"]

        acme.admin.patch(f"/admin/users/{member['id']}/disable")

        assert c.post("/auth/refresh", json={"refresh_token": refresh}).status_code == 401
        r = c.post("/auth/login", json={"email": member["email"], "password": PASSWORD})
        assert r.status_code in (401, 403)
        r = c.post("/auth/otp/request", json={"email": member["email"]})
        assert r.status_code == 200  # generic, never reveals state

    def test_disabled_message_only_after_correct_password(self, acme, make_client):
        member = acme.add_user("meena", "MEMBER")
        acme.admin.patch(f"/admin/users/{member['id']}/disable")
        c = make_client()
        wrong = c.post("/auth/login", json={"email": member["email"], "password": "Wrong!Pass123456"})
        unknown = c.post("/auth/login", json={"email": "nobody@acme.in", "password": "Wrong!Pass123456"})
        assert wrong.status_code == unknown.status_code == 401
        assert wrong.json() == unknown.json()

        right = c.post("/auth/login", json={"email": member["email"], "password": PASSWORD})
        assert right.status_code == 403
        assert "disabled" in right.json()["detail"].lower()

    def test_non_admin_cannot_disable(self, acme):
        member = acme.add_user("meena", "MEMBER")
        other = acme.add_user("ravi", "MEMBER")
        r = member["client"].patch(f"/admin/users/{other['id']}/disable")
        assert r.status_code == 403



# AC5  A Member gets 403 editing someone else's link; the same UPDATE run
#      directly in SQL as that user changes 0 rows.

class TestAC5MemberCannotEditOthersLink:
    def _setup(self, acme):
        coord = acme.add_user("arun", "COORDINATOR")
        owner = acme.add_user("meena", "MEMBER")
        other = acme.add_user("ravi", "MEMBER")
        ws = new_workspace(coord, "Diwali", [(owner, "MEMBER"), (other, "MEMBER")])
        r = owner["client"].post(
            "/links",
            json={"workspace_id": ws, "destination_url": "https://example.com/a"},
        )
        assert r.status_code == 201, r.text
        return coord, owner, other, ws, r.json()

    def test_api_returns_403(self, acme):
        _, owner, other, _, link = self._setup(acme)
        r = other["client"].patch(
            f"/links/{link['id']}", json={"destination_url": "https://evil.example/"}
        )
        assert r.status_code == 403

        # Owner may edit their own link, Coordinator may edit any in the workspace.
        assert owner["client"].patch(
            f"/links/{link['id']}", json={"destination_url": "https://example.com/b"}
        ).status_code == 200

    def test_database_rls_changes_zero_rows(self, acme, app_conn):
        _, owner, other, ws, link = self._setup(acme)
        tenant_id = link["tenant_id"]

        def run_update_as(user_id, role):
            cur = app_conn.cursor()
            cur.execute("SELECT set_config('app.current_tenant_id', %s, true)", (tenant_id,))
            cur.execute("SELECT set_config('app.current_user_id', %s, true)", (user_id,))
            cur.execute("SELECT set_config('app.current_user_role', %s, true)", (role,))
            cur.execute(
                "UPDATE links SET destination_url = 'https://evil.example/' WHERE id = %s",
                (link["id"],),
            )
            n = cur.rowcount
            app_conn.rollback()
            return n

        assert run_update_as(other["id"], "MEMBER") == 0
        assert run_update_as(owner["id"], "MEMBER") == 1  # sanity: owner can

    def test_viewer_cannot_create_or_edit(self, acme):
        coord, owner, _, ws, link = self._setup(acme)
        viewer = acme.add_user("joel", "VIEWER")
        r = coord["client"].post(
            f"/workspaces/{ws}/members",
            json={"email": viewer["email"], "workspace_role": "VIEWER"},
        )
        assert r.status_code == 201
        assert viewer["client"].post(
            "/links", json={"workspace_id": ws, "destination_url": "https://example.com/z"}
        ).status_code == 403
        assert viewer["client"].patch(
            f"/links/{link['id']}", json={"destination_url": "https://example.com/z"}
        ).status_code == 403



# AC6  A user of company B sees zero rows from company A on every list endpoint.

class TestAC6TenantIsolation:
    @pytest.fixture()
    def two_companies(self, tenant_factory):
        a = tenant_factory("acme.in")
        b = tenant_factory("globex.com")
        coord_a = a.add_user("arun", "COORDINATOR")
        member_a = a.add_user("meena", "MEMBER")
        ws_a = new_workspace(coord_a, "Acme Campaign", [(member_a, "MEMBER")])
        r = member_a["client"].post(
            "/links", json={"workspace_id": ws_a, "destination_url": "https://example.com/a"}
        )
        assert r.status_code == 201
        coord_b = b.add_user("bela", "COORDINATOR")
        member_b = b.add_user("max", "MEMBER")
        viewer_b = b.add_user("vik", "VIEWER")
        return dict(
            a=a, b=b, ws_a=ws_a, link_a=r.json(), coord_a=coord_a, member_a=member_a,
            coord_b=coord_b, member_b=member_b, viewer_b=viewer_b,
        )

    @pytest.mark.parametrize("who", ["admin_b", "coord_b", "member_b", "viewer_b"])
    def test_list_endpoints_return_nothing_from_company_a(self, two_companies, who):
        t = two_companies
        client = {
            "admin_b": t["b"].admin,
            "coord_b": t["coord_b"]["client"],
            "member_b": t["member_b"]["client"],
            "viewer_b": t["viewer_b"]["client"],
        }[who]
        a_emails = {"admin@acme.in", "arun@acme.in", "meena@acme.in"}

        if who == "admin_b":
            r = client.get("/admin/users?limit=100")
            assert r.status_code == 200
            emails = {u["email"] for u in r.json()["users"]}
            assert emails and not (emails & a_emails)
            r = client.get("/admin/audit-logs")
            assert r.status_code == 200
            assert t["a"].admin_email not in r.text and "meena@acme.in" not in r.text
        else:
            r = client.get("/workspaces")
            assert r.status_code == 200
            assert t["ws_a"] not in {w["id"] for w in r.json()}

        # direct object probes: never leak, never 200
        if who != "admin_b":
            assert client.get(f"/links/workspace/{t['ws_a']}").status_code in (403, 404)
            assert client.get(f"/links/{t['link_a']['id']}").status_code in (403, 404)

    def test_company_b_cannot_touch_company_a_resources(self, two_companies):
        t = two_companies
        coord_b = t["coord_b"]["client"]
        assert coord_b.get(f"/workspaces/{t['ws_a']}/members").status_code in (403, 404)
        r = coord_b.post(
            f"/workspaces/{t['ws_a']}/members",
            json={"email": "meena@acme.in", "workspace_role": "MEMBER"},
        )
        assert r.status_code in (403, 404)
        r = coord_b.post(
            "/links", json={"workspace_id": t["ws_a"], "destination_url": "https://x.example/"}
        )
        assert r.status_code in (403, 404)
        assert t["b"].admin.get(f"/admin/users/{t['member_a']['id']}").status_code == 404
        assert t["b"].admin.patch(f"/admin/users/{t['member_a']['id']}/disable").status_code == 404

    def test_row_level_security_hides_other_tenants_rows(self, two_companies, app_conn):
        t = two_companies
        cur = app_conn.cursor()
        cur.execute(
            "SELECT set_config('app.current_tenant_id', %s, true)", (t["coord_b"]["tenant_id"],)
        ) if "tenant_id" in t["coord_b"] else None
        # tenant id of company B from the link-less member
        me = t["coord_b"]["client"].get("/auth/me").json()
        cur.execute("SELECT set_config('app.current_tenant_id', %s, true)", (me["tenant_id"],))
        cur.execute("SELECT set_config('app.current_user_id', %s, true)", (me["user_id"],))
        cur.execute("SELECT set_config('app.current_user_role', 'COORDINATOR', true)")
        for table in ("links", "workspaces", "workspace_members", "link_shares"):
            cur.execute(f"SELECT count(*) FROM {table}")
            assert cur.fetchone()[0] == 0, f"{table} leaked rows across tenants"



# AC7  Sharing a link with an invited-but-not-accepted Viewer returns 422; after
#      they accept it succeeds; after the end date the Viewer gets 404.

class TestAC7Sharing:
    def _setup(self, acme):
        coord = acme.add_user("arun", "COORDINATOR")
        member = acme.add_user("meena", "MEMBER")
        ws = new_workspace(coord, "Diwali", [(member, "MEMBER")])
        r = member["client"].post(
            "/links", json={"workspace_id": ws, "destination_url": "https://example.com/a"}
        )
        assert r.status_code == 201
        return coord, member, ws, r.json()

    def test_422_until_accepted_then_ok_then_404_after_end_date(self, acme, su):
        coord, member, ws, link = self._setup(acme)

        pending = acme.invite("joel", "VIEWER")  # invited, not accepted
        r = member["client"].post(f"/links/{link['id']}/shares", json={"user_id": pending["user_id"]})
        assert r.status_code == 422

        viewer = acme.accept(pending)
        r = member["client"].post(f"/links/{link['id']}/shares", json={"user_id": viewer["id"]})
        assert r.status_code == 201, r.text

        # Default end date is 30 days.
        ends = datetime.fromisoformat(r.json()["expires_at"])
        days = (ends - datetime.now(timezone.utc)).total_seconds() / 86400
        assert 29 < days < 31

        assert viewer["client"].get(f"/links/{link['id']}").status_code == 200

        su.cursor().execute("UPDATE link_shares SET expires_at = now() - interval '1 minute'")
        assert viewer["client"].get(f"/links/{link['id']}").status_code == 404

    def test_disabled_viewer_cannot_be_shared_with(self, acme):
        _, member, _, link = self._setup(acme)
        viewer = acme.add_user("joel", "VIEWER")
        acme.admin.patch(f"/admin/users/{viewer['id']}/disable")
        r = member["client"].post(f"/links/{link['id']}/shares", json={"user_id": viewer["id"]})
        assert r.status_code == 422

    def test_cannot_share_with_a_member(self, acme):
        _, member, _, link = self._setup(acme)
        other = acme.add_user("ravi", "MEMBER")
        r = member["client"].post(f"/links/{link['id']}/shares", json={"user_id": other["id"]})
        assert r.status_code == 422

    def test_member_can_share_only_own_links_and_viewer_cannot_share(self, acme):
        coord, member, ws, link = self._setup(acme)
        other = acme.add_user("ravi", "MEMBER")
        acme_ws = ws
        coord["client"].post(
            f"/workspaces/{acme_ws}/members", json={"email": other["email"], "workspace_role": "MEMBER"}
        )
        viewer = acme.add_user("joel", "VIEWER")
        r = other["client"].post(f"/links/{link['id']}/shares", json={"user_id": viewer["id"]})
        assert r.status_code == 403
        r = viewer["client"].post(f"/links/{link['id']}/shares", json={"user_id": viewer["id"]})
        assert r.status_code == 403

    def test_viewer_sees_shared_link_in_shared_with_me_without_any_uuid(self, acme):
        _, member, _, link = self._setup(acme)
        viewer = acme.add_user("joel", "VIEWER")
        assert member["client"].post(
            f"/links/{link['id']}/shares", json={"user_id": viewer["id"]}
        ).status_code == 201

        r = viewer["client"].get("/links/shared-with-me")
        assert r.status_code == 200, r.text
        rows = r.json()
        assert len(rows) == 1
        row = rows[0]
        assert row["link"]["id"] == link["id"]
        assert row["shared_by_name"]
        assert row["expires_at"]
        assert row["workspace_name"] == "Diwali"   # name is visible although the Viewer is not a member

    def test_share_picker_lists_viewers_with_reasons(self, acme):
        _, member, _, link = self._setup(acme)
        active = acme.add_user("sanjay", "VIEWER")
        pending = acme.invite("sanya", "VIEWER")
        disabled = acme.add_user("sanjeev", "VIEWER")
        acme.admin.patch(f"/admin/users/{disabled['id']}/disable")
        acme.add_user("sanjana", "MEMBER")

        r = member["client"].get(f"/links/{link['id']}/share-candidates", params={"search": "san"})
        assert r.status_code == 200, r.text
        by_email = {c["email"]: c for c in r.json()}
        assert by_email[active["email"]]["eligible"] is True
        assert by_email[pending["email"]]["eligible"] is False
        assert "not accepted" in by_email[pending["email"]]["reason"].lower()
        assert by_email[disabled["email"]]["eligible"] is False
        assert "disabled" in by_email[disabled["email"]]["reason"].lower()
        member_row = by_email["sanjana@acme.in"]
        assert member_row["eligible"] is False
        assert "workspace" in member_row["reason"].lower()



# AC8  GET /code returns 302 with the right Location; after the destination is
#      edited, the next request returns the new one.

class TestAC8Redirect:
    def _link(self, acme, alias="diwali-mix"):
        coord = acme.add_user("arun", "COORDINATOR")
        ws = new_workspace(coord, "Diwali")
        r = coord["client"].post(
            "/links",
            json={
                "workspace_id": ws,
                "destination_url": "https://open.spotify.com/playlist/one",
                "custom_alias": alias,
            },
        )
        assert r.status_code == 201, r.text
        return coord, r.json()

    def test_302_then_new_destination_on_next_request(self, acme, client):
        coord, link = self._link(acme)
        r = client.get("/diwali-mix")
        assert r.status_code == 302
        assert r.headers["location"] == "https://open.spotify.com/playlist/one"
        assert "private" in r.headers["cache-control"] and "max-age=90" in r.headers["cache-control"]

        r = coord["client"].patch(
            f"/links/{link['id']}", json={"destination_url": "https://open.spotify.com/playlist/two"}
        )
        assert r.status_code == 200
        assert link["short_code"] == "diwali-mix"  # the code never changes

        r = client.get("/diwali-mix")
        assert r.status_code == 302
        assert r.headers["location"] == "https://open.spotify.com/playlist/two"

    def test_unknown_code_is_404_and_never_cached(self, client):
        r = client.get("/does-not-exist")
        assert r.status_code == 404
        assert "no-store" in r.headers.get("cache-control", "") or "no-cache" in r.headers.get("cache-control", "")

    def test_never_a_301(self, acme, client):
        self._link(acme)
        assert client.get("/diwali-mix").status_code != 301

    def test_plus_suffix_shows_preview_not_redirect(self, acme, client):
        self._link(acme)
        r = client.get("/diwali-mix+")
        assert r.status_code == 200
        assert "open.spotify.com" in r.text

    def test_auto_codes_are_seven_char_base62(self, acme):
        coord = acme.add_user("arun", "COORDINATOR")
        ws = new_workspace(coord, "Diwali")
        r = coord["client"].post(
            "/links", json={"workspace_id": ws, "destination_url": "https://example.com/"}
        )
        code = r.json()["short_code"]
        assert len(code) == 7 and code.isalnum()

    def test_alias_rules(self, acme):
        coord = acme.add_user("arun", "COORDINATOR")
        member = acme.add_user("meena", "MEMBER")
        ws = new_workspace(coord, "Diwali", [(member, "MEMBER")])

        def create(user, alias):
            return user["client"].post(
                "/links",
                json={"workspace_id": ws, "destination_url": "https://example.com/", "custom_alias": alias},
            )

        assert create(coord, "dw").status_code == 201          # <=3 chars: coordinator only
        assert create(member, "ab").status_code in (400, 403, 422)
        assert create(member, "abc").status_code in (400, 403, 422)
        assert create(member, "summer-sale").status_code == 201  # hyphens allowed
        assert create(coord, "dw").status_code == 409           # taken
        for reserved in ("admin", "api", "login"):
            assert create(coord, reserved).status_code in (400, 422)
        assert create(member, "bad_alias!").status_code in (400, 422)

    def test_destination_must_be_http_or_https(self, acme):
        coord = acme.add_user("arun", "COORDINATOR")
        ws = new_workspace(coord, "Diwali")
        for url in ("javascript:alert(1)", "ftp://example.com/x", "file:///etc/passwd"):
            r = coord["client"].post("/links", json={"workspace_id": ws, "destination_url": url})
            assert r.status_code in (400, 422), url
