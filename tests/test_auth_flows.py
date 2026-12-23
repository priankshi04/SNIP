"""
Magic-link invites, password reset (OTP + magic link) and email sign-in code.
Source: "magic link, reset password, with otp, otp login.pdf" + PRD §4-§6.
"""
import pytest

from conftest import PASSWORD

NEW_PASSWORD = "Another#Str0ng-Pass9"



# Set-password screen / FRA8

class TestPasswordRules:
    @pytest.mark.parametrize(
        "bad",
        [
            "Sh0rt!pw",                  # < 12 chars
            "alllowercase123!!",         # no upper case
            "ALLUPPERCASE123!!",         # no lower case
            "NoNumbersHere!!!!",         # no digit
            "NoSymbolsHere12345",        # no symbol
            "Meena#Tester123!",          # contains the person's name
            "Meena0Pass!word1",          # contains e-mail local part
            "Password1234",              # breached list (and no symbol)
        ],
    )
    def test_invite_accept_enforces_policy(self, acme, make_client, bad):
        invite = acme.invite("meena", "MEMBER")
        r = make_client().post(
            "/invitations/accept", json={"token": invite["token"], "new_password": bad}
        )
        assert r.status_code == 400, (bad, r.text)

        # the link survives a rejected password (still works once)
        r = make_client().post(
            "/invitations/accept", json={"token": invite["token"], "new_password": PASSWORD}
        )
        assert r.status_code == 200

    def test_invite_accept_signs_user_in_as_active_with_verified_email(self, acme, su):
        invite = acme.invite("meena", "MEMBER")
        acme.accept(invite)
        cur = su.cursor()
        cur.execute(
            "SELECT status, is_email_verified, password_hash IS NOT NULL FROM users WHERE email=%s",
            (invite["email"],),
        )
        assert cur.fetchone() == ("ACTIVE", True, True)

    def test_signup_enforces_policy_too(self, client, outbox):
        r = client.post(
            "/auth/signup",
            json={
                "company_name": "Acme",
                "full_name": "Boss Person",
                "work_email": "boss@acme.in",
                "password": "alllowercasepassword",
            },
        )
        assert r.status_code in (400, 422)
        assert not outbox



# Password sign-in

class TestPasswordLogin:
    def test_invited_user_cannot_sign_in_before_accepting(self, acme, client):
        invite = acme.invite("meena", "MEMBER")
        r = client.post("/auth/login", json={"email": invite["email"], "password": PASSWORD})
        assert r.status_code == 401

    def test_no_account_state_leaks(self, acme, client):
        a = client.post("/auth/login", json={"email": "ghost@acme.in", "password": PASSWORD})
        b = client.post("/auth/login", json={"email": acme.admin_email, "password": "Wrong#Pass12345"})
        assert a.status_code == b.status_code == 401
        assert a.json() == b.json()



# Email sign-in code (OTP login)

class TestOtpLogin:
    def test_request_then_verify_gives_a_session(self, acme, client, outbox):
        member = acme.add_user("meena", "MEMBER")
        r = client.post("/auth/otp/request", json={"email": member["email"]})
        assert r.status_code == 200
        code = outbox.last_otp(member["email"])
        r = client.post("/auth/otp/verify", json={"email": member["email"], "otp": code})
        assert r.status_code == 200, r.text
        token = r.json()["access_token"]
        me = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert me.status_code == 200 and me.json()["email"] == member["email"]

    def test_code_is_single_use(self, acme, client, outbox):
        member = acme.add_user("meena", "MEMBER")
        client.post("/auth/otp/request", json={"email": member["email"]})
        code = outbox.last_otp(member["email"])
        assert client.post("/auth/otp/verify", json={"email": member["email"], "otp": code}).status_code == 200
        assert client.post("/auth/otp/verify", json={"email": member["email"], "otp": code}).status_code == 401

    def test_new_request_cancels_the_old_code(self, acme, client, outbox):
        member = acme.add_user("meena", "MEMBER")
        client.post("/auth/otp/request", json={"email": member["email"]})
        first = outbox.last_otp(member["email"])
        client.post("/auth/otp/request", json={"email": member["email"]})
        second = outbox.last_otp(member["email"])
        if first != second:
            assert client.post("/auth/otp/verify", json={"email": member["email"], "otp": first}).status_code == 401
        assert client.post("/auth/otp/verify", json={"email": member["email"], "otp": second}).status_code == 200

    def test_unknown_and_pending_emails_get_the_same_answer_and_no_mail(self, acme, client, outbox):
        invite = acme.invite("meena", "MEMBER")
        before = len(outbox.to(invite["email"]))
        a = client.post("/auth/otp/request", json={"email": "ghost@acme.in"})
        b = client.post("/auth/otp/request", json={"email": invite["email"]})
        assert a.status_code == b.status_code == 200
        assert a.json() == b.json()
        assert not outbox.to("ghost@acme.in")
        assert len(outbox.to(invite["email"])) == before  # only the invite itself

    def test_email_states_expiry_in_plain_words(self, acme, client, outbox):
        member = acme.add_user("meena", "MEMBER")
        client.post("/auth/otp/request", json={"email": member["email"]})
        assert "10 minutes" in outbox.last_to(member["email"])["body"]



# Forgot password: email -> code -> new password

class TestForgotPasswordOtp:
    def test_full_flow_and_other_sessions_are_signed_out(self, acme, make_client, outbox):
        member = acme.add_user("meena", "MEMBER")
        old_session = member["client"]
        assert old_session.get("/auth/me").status_code == 200

        c = make_client()
        r = c.post("/auth/password/forgot/otp", json={"email": member["email"]})
        assert r.status_code == 200
        code = outbox.last_otp(member["email"])
        r = c.post(
            "/auth/password/reset/otp/verify",
            json={"email": member["email"], "otp": code, "new_password": NEW_PASSWORD},
        )
        assert r.status_code == 200, r.text

        assert old_session.get("/auth/me").status_code == 401           # FRA7
        assert c.post("/auth/login", json={"email": member["email"], "password": PASSWORD}).status_code == 401
        assert c.post("/auth/login", json={"email": member["email"], "password": NEW_PASSWORD}).status_code == 200

    def test_weak_new_password_is_refused_and_code_not_wasted(self, acme, client, outbox):
        member = acme.add_user("meena", "MEMBER")
        client.post("/auth/password/forgot/otp", json={"email": member["email"]})
        code = outbox.last_otp(member["email"])
        r = client.post(
            "/auth/password/reset/otp/verify",
            json={"email": member["email"], "otp": code, "new_password": "short"},
        )
        assert r.status_code in (400, 422)
        r = client.post(
            "/auth/password/reset/otp/verify",
            json={"email": member["email"], "otp": code, "new_password": NEW_PASSWORD},
        )
        assert r.status_code == 200

    def test_unknown_email_gets_the_same_answer(self, acme, client, outbox):
        known = client.post("/auth/password/forgot/otp", json={"email": acme.admin_email})
        unknown = client.post("/auth/password/forgot/otp", json={"email": "ghost@acme.in"})
        assert known.status_code == unknown.status_code == 200
        assert known.json() == unknown.json()
        assert not outbox.to("ghost@acme.in")

    def test_max_three_codes_per_hour(self, acme, make_client, outbox, monkeypatch):
        from app.core.config import settings
        monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", False)  # isolate this rule
        member = acme.add_user("meena", "MEMBER")
        c = make_client()
        before = len(outbox.to(member["email"]))
        for _ in range(5):
            assert c.post("/auth/password/forgot/otp", json={"email": member["email"]}).status_code == 200
        assert len(outbox.to(member["email"])) - before == 3

    def test_five_wrong_codes_cancel_the_code(self, acme, client, outbox):
        member = acme.add_user("meena", "MEMBER")
        client.post("/auth/password/forgot/otp", json={"email": member["email"]})
        good = outbox.last_otp(member["email"])
        bad = "000000" if good != "000000" else "111111"
        for _ in range(5):
            r = client.post(
                "/auth/password/reset/otp/verify",
                json={"email": member["email"], "otp": bad, "new_password": NEW_PASSWORD},
            )
            assert r.status_code == 400
        r = client.post(
            "/auth/password/reset/otp/verify",
            json={"email": member["email"], "otp": good, "new_password": NEW_PASSWORD},
        )
        assert r.status_code == 400



# Reset magic link (admin "Send reset link", or "Forgot password" link option)

class TestResetLink:
    def _send(self, acme, member):
        r = acme.admin.post(f"/admin/users/{member['id']}/reset-link")
        assert r.status_code == 200, r.text
        return acme.outbox.last_link_token(member["email"])

    def test_admin_sends_link_which_works_once_and_signs_everyone_out(self, acme, make_client):
        member = acme.add_user("meena", "MEMBER")
        token = self._send(acme, member)

        body = acme.outbox.last_to(member["email"])["body"]
        assert "30 minutes" in body and "/reset-password?token=" in body

        c = make_client()
        r = c.post(
            "/auth/password/reset/link/verify",
            json={"token": token, "new_password": NEW_PASSWORD},
        )
        assert r.status_code == 200, r.text
        assert member["client"].get("/auth/me").status_code == 401

        r = c.post(
            "/auth/password/reset/link/verify",
            json={"token": token, "new_password": "Yet#Another-Pass77"},
        )
        assert r.status_code == 400  # single use
        assert c.post("/auth/login", json={"email": member["email"], "password": NEW_PASSWORD}).status_code == 200

    def test_link_lives_thirty_minutes_and_is_stored_hashed(self, acme, su):
        member = acme.add_user("meena", "MEMBER")
        token = self._send(acme, member)
        cur = su.cursor()
        cur.execute(
            "SELECT extract(epoch FROM (expires_at - created_at)), token_hash FROM auth_challenges "
            "WHERE purpose='PASSWORD_RESET_LINK'"
        )
        seconds, stored = cur.fetchone()
        assert round(seconds) == 1800
        assert stored != token and len(stored) == 64

    def test_expired_link_is_refused(self, acme, su, make_client):
        member = acme.add_user("meena", "MEMBER")
        token = self._send(acme, member)
        su.cursor().execute(
            "UPDATE auth_challenges SET expires_at = now() - interval '1 second' "
            "WHERE purpose='PASSWORD_RESET_LINK'"
        )
        r = make_client().post(
            "/auth/password/reset/link/verify", json={"token": token, "new_password": NEW_PASSWORD}
        )
        assert r.status_code == 400

    def test_new_link_cancels_the_old_one(self, acme, make_client):
        member = acme.add_user("meena", "MEMBER")
        first = self._send(acme, member)
        second = self._send(acme, member)
        c = make_client()
        assert c.post(
            "/auth/password/reset/link/verify", json={"token": first, "new_password": NEW_PASSWORD}
        ).status_code == 400
        assert c.post(
            "/auth/password/reset/link/verify", json={"token": second, "new_password": NEW_PASSWORD}
        ).status_code == 200

    def test_weak_password_via_link_is_refused(self, acme, make_client):
        member = acme.add_user("meena", "MEMBER")
        token = self._send(acme, member)
        r = make_client().post(
            "/auth/password/reset/link/verify", json={"token": token, "new_password": "short1!A"}
        )
        assert r.status_code in (400, 422)

    def test_only_admins_can_send_reset_links_and_only_to_active_users_of_their_company(
        self, acme, tenant_factory
    ):
        member = acme.add_user("meena", "MEMBER")
        other = acme.add_user("ravi", "MEMBER")
        assert member["client"].post(f"/admin/users/{other['id']}/reset-link").status_code == 403

        invited = acme.invite("joel", "VIEWER")
        assert acme.admin.post(f"/admin/users/{invited['user_id']}/reset-link").status_code == 409

        globex = tenant_factory("globex.com")
        assert globex.admin.post(f"/admin/users/{member['id']}/reset-link").status_code == 404

    def test_legacy_hybrid_endpoints_are_gone(self, client):
        for path in (
            "/auth/password/password-reset/request",
            "/auth/password/password-reset/verify-otp",
            "/auth/password/password-reset/confirm",
            "/auth/set-password",
        ):
            assert client.post(path, json={}).status_code in (404, 405)



# Invite email content

class TestInviteEmail:
    def test_contains_inviter_company_role_note_expiry_and_plain_link(self, acme, outbox):
        r = acme.admin.post(
            "/admin/users/invite",
            json={
                "full_name": "Meena S",
                "email": "meena@acme.in",
                "role": "MEMBER",
                "expiry_hours": 48,
                "note": "Welcome to the Diwali team!",
            },
        )
        assert r.status_code == 201
        msg = outbox.last_to("meena@acme.in")
        assert "Admin Person" in msg["subject"] and "Acme" in msg["subject"]
        body = msg["body"]
        assert "Member" in body and "Acme" in body
        assert "Welcome to the Diwali team!" in body
        assert "/accept-invitation?token=" in body
        assert "expires on" in body

    def test_rejects_header_injection_in_names(self, acme, outbox):
        r = acme.admin.post(
            "/admin/users/invite",
            json={
                "full_name": "Evil\r\nBcc: attacker@example.com",
                "email": "meena@acme.in",
                "role": "MEMBER",
                "expiry_hours": 24,
            },
        )
        # either refused or sanitised - never an extra header
        if r.status_code == 201:
            assert "attacker@example.com" not in outbox.last_to("meena@acme.in")["subject"]
