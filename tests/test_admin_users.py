"""
Admin console: user list states and actions (PRD FRI7) - all by user, no UUID pasting.
"""
from conftest import new_workspace


def _row(admin, email):
    r = admin.get("/admin/users?limit=100")
    assert r.status_code == 200, r.text
    return {u["email"]: u for u in r.json()["users"]}[email]


class TestInviteStatesInUserList:
    def test_statuses_follow_the_invite_lifecycle(self, acme, su):
        sent = acme.invite("meena", "MEMBER")
        expired = acme.invite("joel", "VIEWER")
        revoked = acme.invite("ravi", "MEMBER")
        active = acme.add_user("arun", "COORDINATOR")
        gone = acme.add_user("kavya", "MEMBER")

        su.cursor().execute(
            "UPDATE invitations SET expires_at = now() - interval '1 hour' "
            "WHERE user_id = %s", (expired["user_id"],)
        )
        acme.admin.post(f"/admin/users/invitations/{revoked['invitation_id']}/revoke")
        acme.admin.patch(f"/admin/users/{gone['id']}/disable")

        assert _row(acme.admin, sent["email"])["invite_status"] == "SENT"
        assert _row(acme.admin, expired["email"])["invite_status"] == "EXPIRED"
        assert _row(acme.admin, revoked["email"])["invite_status"] == "REVOKED"
        assert _row(acme.admin, active["email"])["invite_status"] is None
        assert _row(acme.admin, gone["email"])["invite_status"] is None
        assert _row(acme.admin, sent["email"])["invitation_id"] == sent["invitation_id"]
        assert _row(acme.admin, sent["email"])["invite_expires_at"]

    def test_status_tracks_the_newest_invite(self, acme):
        invite = acme.invite("meena", "MEMBER")
        r = acme.admin.post(f"/admin/users/{invite['user_id']}/resend", json={"expiry_hours": 48})
        assert r.status_code == 200, r.text
        row = _row(acme.admin, invite["email"])
        assert row["invite_status"] == "SENT"
        assert row["invitation_id"] == r.json()["invitation_id"] != invite["invitation_id"]


class TestResendAndRevokeByUser:
    def test_resend_sent_invite_replaces_the_old_link(self, acme, make_client, outbox):
        invite = acme.invite("meena", "MEMBER")
        r = acme.admin.post(f"/admin/users/{invite['user_id']}/resend", json={"expiry_hours": 24})
        assert r.status_code == 200
        new_token = outbox.last_link_token(invite["email"])
        anon = make_client()
        assert anon.post("/invitations/verify", json={"token": invite["token"]}).status_code == 410
        assert anon.post("/invitations/verify", json={"token": new_token}).status_code == 200

    def test_resend_expired_invite_works(self, acme, su, make_client, outbox):
        invite = acme.invite("joel", "VIEWER")
        su.cursor().execute("UPDATE invitations SET expires_at = now() - interval '1 hour'")
        assert acme.admin.post(f"/admin/users/{invite['user_id']}/resend").status_code == 200
        token = outbox.last_link_token(invite["email"])
        assert make_client().post("/invitations/verify", json={"token": token}).status_code == 200

    def test_revoke_then_invite_again(self, acme, make_client, outbox):
        invite = acme.invite("ravi", "MEMBER")
        r = acme.admin.post(f"/admin/users/{invite['user_id']}/revoke", json={"reason": "Wrong team"})
        assert r.status_code == 200, r.text
        anon = make_client()
        r = anon.post("/invitations/verify", json={"token": invite["token"]})
        assert r.status_code == 410 and "revoked" in r.json()["detail"].lower()
        assert _row(acme.admin, invite["email"])["invite_status"] == "REVOKED"

        # "Invite again" is the same resend action on a revoked invite.
        r = acme.admin.post(f"/admin/users/{invite['user_id']}/resend", json={"expiry_hours": 168})
        assert r.status_code == 200, r.text
        assert _row(acme.admin, invite["email"])["invite_status"] == "SENT"
        token = outbox.last_link_token(invite["email"])
        assert anon.post("/invitations/verify", json={"token": token}).status_code == 200

    def test_revoke_reason_reaches_the_audit_log(self, acme):
        invite = acme.invite("ravi", "MEMBER")
        acme.admin.post(f"/admin/users/{invite['user_id']}/revoke", json={"reason": "Wrong team"})
        r = acme.admin.get("/admin/audit-logs")
        assert r.status_code == 200
        assert "Wrong team" in r.text

    def test_disable_reason_reaches_the_audit_log(self, acme):
        member = acme.add_user("meena", "MEMBER")
        r = acme.admin.patch(f"/admin/users/{member['id']}/disable", json={"reason": "Left the company"})
        assert r.status_code == 200
        assert "Left the company" in acme.admin.get("/admin/audit-logs").text

    def test_joined_users_cannot_be_resent_or_revoked(self, acme):
        member = acme.add_user("meena", "MEMBER")
        assert acme.admin.post(f"/admin/users/{member['id']}/resend").status_code == 409

    def test_only_admins_and_only_own_company(self, acme, tenant_factory):
        invite = acme.invite("meena", "MEMBER")
        member = acme.add_user("ravi", "MEMBER")
        assert member["client"].post(f"/admin/users/{invite['user_id']}/resend").status_code == 403
        assert member["client"].post(f"/admin/users/{invite['user_id']}/revoke").status_code == 403
        other = tenant_factory("globex.com")
        assert other.admin.post(f"/admin/users/{invite['user_id']}/resend").status_code == 404
        assert other.admin.post(f"/admin/users/{invite['user_id']}/revoke").status_code == 404


class TestLinkOwnerNames:
    def test_links_carry_the_owner_name_not_just_a_uuid(self, acme):
        coord = acme.add_user("arun", "COORDINATOR")
        meena = acme.add_user("meena", "MEMBER")
        joel = acme.add_user("joel", "VIEWER")
        ws = new_workspace(coord, "Diwali", [(meena, "MEMBER"), (joel, "VIEWER")])
        link = meena["client"].post(
            "/links", json={"workspace_id": ws, "destination_url": "https://example.com/a"}
        ).json()
        assert link["owner_name"] == "Meena Tester"

        listing = joel["client"].get(f"/links/workspace/{ws}").json()
        assert [l["owner_name"] for l in listing] == ["Meena Tester"]
        assert joel["client"].get(f"/links/{link['id']}").json()["owner_name"] == "Meena Tester"

        meena["client"].post(f"/links/{link['id']}/shares", json={"user_id": acme.add_user('sam', 'VIEWER')['id']})
        sam = [u for u in acme.users.values() if u["email"] == "sam@acme.in"][0]
        row = sam["client"].get("/links/shared-with-me").json()[0]
        assert row["link"]["owner_name"] == "Meena Tester"
