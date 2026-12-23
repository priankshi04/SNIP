"""
RBAC for workspaces and people (PRD §2 permission matrix, FRW1-FRW3).

Focus: Coordinators add people by NAME / EMAIL (never by UUID); Members and
Viewers only see workspaces they belong to; Admins stay out of workspaces.
"""
from conftest import new_workspace


def _ws_member_ids(client, ws):
    r = client.get(f"/workspaces/{ws}/members")
    assert r.status_code == 200, r.text
    return {m["email"]: m for m in r.json()}


class TestCoordinatorAddsPeopleByNameOrEmail:
    def test_search_by_name_fragment_returns_names_and_emails_not_just_ids(self, acme):
        coord = acme.add_user("arun", "COORDINATOR")
        acme.add_user("meena", "MEMBER")
        acme.add_user("ravi", "MEMBER")
        acme.add_user("joel", "VIEWER")
        ws = new_workspace(coord, "Diwali")

        r = coord["client"].get(f"/workspaces/{ws}/members/eligible", params={"search": "mee"})
        assert r.status_code == 200
        rows = r.json()
        assert [x["email"] for x in rows] == ["meena@acme.in"]
        assert rows[0]["full_name"] == "Meena Tester"
        assert rows[0]["company_role"] == "MEMBER"

        # by e-mail fragment, across Members and Viewers
        r = coord["client"].get(f"/workspaces/{ws}/members/eligible", params={"search": "@acme"})
        assert {x["email"] for x in r.json()} == {"meena@acme.in", "ravi@acme.in", "joel@acme.in"}

    def test_search_excludes_people_already_in_the_workspace_and_inactive_users(self, acme):
        coord = acme.add_user("arun", "COORDINATOR")
        meena = acme.add_user("meena", "MEMBER")
        acme.invite("pending", "MEMBER")                      # invited, not accepted
        gone = acme.add_user("gone", "MEMBER")
        acme.admin.patch(f"/admin/users/{gone['id']}/disable")
        ws = new_workspace(coord, "Diwali", [(meena, "MEMBER")])

        r = coord["client"].get(f"/workspaces/{ws}/members/eligible", params={"search": "acme"})
        assert r.json() == []

    def test_add_by_email_is_case_insensitive_and_list_has_full_names(self, acme):
        coord = acme.add_user("arun", "COORDINATOR")
        meena = acme.add_user("meena", "MEMBER")
        ws = new_workspace(coord, "Diwali")

        r = coord["client"].post(
            f"/workspaces/{ws}/members",
            json={"email": "MEENA@Acme.in", "workspace_role": "MEMBER"},
        )
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["full_name"] == "Meena Tester"
        assert body["workspace_role"] == "MEMBER"

        members = _ws_member_ids(coord["client"], ws)
        assert members[meena["email"]]["full_name"] == "Meena Tester"

    def test_add_by_user_id_still_works_for_api_clients(self, acme):
        coord = acme.add_user("arun", "COORDINATOR")
        meena = acme.add_user("meena", "MEMBER")
        ws = new_workspace(coord, "Diwali")
        r = coord["client"].post(
            f"/workspaces/{ws}/members",
            json={"user_id": meena["id"], "workspace_role": "MEMBER"},
        )
        assert r.status_code == 201, r.text

    def test_must_give_email_or_user_id(self, acme):
        coord = acme.add_user("arun", "COORDINATOR")
        ws = new_workspace(coord, "Diwali")
        r = coord["client"].post(f"/workspaces/{ws}/members", json={"workspace_role": "MEMBER"})
        assert r.status_code == 422

    def test_cannot_add_coordinators_admins_pending_disabled_or_duplicates(self, acme):
        coord = acme.add_user("arun", "COORDINATOR")
        other_coord = acme.add_user("zoya", "COORDINATOR")
        meena = acme.add_user("meena", "MEMBER")
        pending = acme.invite("pending", "MEMBER")
        gone = acme.add_user("gone", "MEMBER")
        acme.admin.patch(f"/admin/users/{gone['id']}/disable")
        ws = new_workspace(coord, "Diwali", [(meena, "MEMBER")])

        def add(email):
            return coord["client"].post(
                f"/workspaces/{ws}/members", json={"email": email, "workspace_role": "MEMBER"}
            ).status_code

        assert add(other_coord["email"]) == 400        # only Members/Viewers
        assert add(acme.admin_email) == 400
        assert add(pending["email"]) == 400            # must be active
        assert add(gone["email"]) == 400
        assert add(meena["email"]) == 409              # duplicate
        assert add("nobody@acme.in") == 404

    def test_workspace_role_can_differ_from_company_role(self, acme):
        coord = acme.add_user("arun", "COORDINATOR")
        meena = acme.add_user("meena", "MEMBER")
        ws = new_workspace(coord, "Diwali")
        r = coord["client"].post(
            f"/workspaces/{ws}/members", json={"email": meena["email"], "workspace_role": "VIEWER"}
        )
        assert r.status_code == 201
        assert r.json()["workspace_role"] == "VIEWER" and r.json()["company_role"] == "MEMBER"

    def test_remove_member(self, acme):
        coord = acme.add_user("arun", "COORDINATOR")
        meena = acme.add_user("meena", "MEMBER")
        ws = new_workspace(coord, "Diwali", [(meena, "MEMBER")])
        assert coord["client"].delete(f"/workspaces/{ws}/members/{meena['id']}").status_code == 204
        assert _ws_member_ids(coord["client"], ws) == {}
        assert meena["client"].get("/workspaces").json() == []


class TestWorkspaceVisibilityAndRoles:
    def test_members_and_viewers_see_only_their_workspaces(self, acme):
        coord = acme.add_user("arun", "COORDINATOR")
        meena = acme.add_user("meena", "MEMBER")
        joel = acme.add_user("joel", "VIEWER")
        mine = new_workspace(coord, "Diwali", [(meena, "MEMBER"), (joel, "VIEWER")])
        new_workspace(coord, "Secret")

        for u in (meena, joel):
            r = u["client"].get("/workspaces")
            assert [w["id"] for w in r.json()] == [mine]

    def test_only_coordinators_create_or_archive_workspaces(self, acme):
        coord = acme.add_user("arun", "COORDINATOR")
        meena = acme.add_user("meena", "MEMBER")
        joel = acme.add_user("joel", "VIEWER")
        for who in (meena, joel, {"client": acme.admin}):
            assert who["client"].post("/workspaces", json={"name": "Nope"}).status_code == 403
        ws = new_workspace(coord, "Diwali", [(meena, "MEMBER")])
        assert meena["client"].patch(f"/workspaces/{ws}/archive").status_code == 403
        assert coord["client"].patch(f"/workspaces/{ws}/archive").status_code == 200
        assert coord["client"].get("/workspaces").json() == []

    def test_admin_does_not_use_workspaces(self, acme):
        assert acme.admin.get("/workspaces").status_code == 403

    def test_members_and_viewers_cannot_manage_people(self, acme):
        coord = acme.add_user("arun", "COORDINATOR")
        meena = acme.add_user("meena", "MEMBER")
        joel = acme.add_user("joel", "VIEWER")
        ws = new_workspace(coord, "Diwali", [(meena, "MEMBER"), (joel, "VIEWER")])
        for u in (meena, joel):
            c = u["client"]
            assert c.post(f"/workspaces/{ws}/members", json={"email": "x@acme.in", "workspace_role": "MEMBER"}).status_code == 403
            assert c.get(f"/workspaces/{ws}/members").status_code == 403
            assert c.get(f"/workspaces/{ws}/members/eligible", params={"search": "a"}).status_code == 403
            assert c.delete(f"/workspaces/{ws}/members/{joel['id']}").status_code == 403

    def test_another_coordinator_cannot_manage_my_workspace(self, acme):
        arun = acme.add_user("arun", "COORDINATOR")
        zoya = acme.add_user("zoya", "COORDINATOR")
        meena = acme.add_user("meena", "MEMBER")
        ws = new_workspace(arun, "Diwali")
        r = zoya["client"].post(
            f"/workspaces/{ws}/members", json={"email": meena["email"], "workspace_role": "MEMBER"}
        )
        # 403 (known but not yours) or 404 (RLS hides it) - never success.
        assert r.status_code in (403, 404)

    def test_database_blocks_membership_writes_by_non_owners(self, acme, app_conn):
        """RLS layer, independent of the API: a Member cannot insert a membership."""
        arun = acme.add_user("arun", "COORDINATOR")
        meena = acme.add_user("meena", "MEMBER")
        ravi = acme.add_user("ravi", "MEMBER")
        ws = new_workspace(arun, "Diwali", [(meena, "MEMBER")])
        tenant_id = arun["client"].get("/auth/me").json()["tenant_id"]

        cur = app_conn.cursor()
        cur.execute("SELECT set_config('app.current_tenant_id', %s, true)", (tenant_id,))
        cur.execute("SELECT set_config('app.current_user_id', %s, true)", (meena["id"],))
        cur.execute("SELECT set_config('app.current_user_role', 'MEMBER', true)")
        import psycopg2
        try:
            cur.execute(
                "INSERT INTO workspace_members (workspace_id, user_id, tenant_id, workspace_role, added_by_user_id) "
                "VALUES (%s, %s, %s, 'MEMBER', %s)",
                (ws, ravi["id"], tenant_id, meena["id"]),
            )
            inserted = True
        except psycopg2.errors.InsufficientPrivilege:
            inserted = False
        app_conn.rollback()
        assert inserted is False


class TestViewerAccessOptions:
    """Option A (workspace membership) and Option B (single-link share)."""

    def _setup(self, acme):
        coord = acme.add_user("arun", "COORDINATOR")
        meena = acme.add_user("meena", "MEMBER")
        ws = new_workspace(coord, "Diwali", [(meena, "MEMBER")])
        link = meena["client"].post(
            "/links", json={"workspace_id": ws, "destination_url": "https://example.com/a"}
        ).json()
        return coord, meena, ws, link

    def test_option_a_viewer_in_workspace_sees_its_links(self, acme):
        coord, _, ws, link = self._setup(acme)
        joel = acme.add_user("joel", "VIEWER")
        assert coord["client"].post(
            f"/workspaces/{ws}/members", json={"email": joel["email"], "workspace_role": "VIEWER"}
        ).status_code == 201
        r = joel["client"].get(f"/links/workspace/{ws}")
        assert r.status_code == 200 and [x["id"] for x in r.json()] == [link["id"]]
        assert joel["client"].get(f"/links/{link['id']}").status_code == 200

    def test_option_b_viewer_sees_only_the_shared_link(self, acme):
        coord, meena, ws, link = self._setup(acme)
        second = meena["client"].post(
            "/links", json={"workspace_id": ws, "destination_url": "https://example.com/b"}
        ).json()
        joel = acme.add_user("joel", "VIEWER")
        assert meena["client"].post(f"/links/{link['id']}/shares", json={"user_id": joel["id"]}).status_code == 201

        assert joel["client"].get(f"/links/{link['id']}").status_code == 200
        assert joel["client"].get(f"/links/{second['id']}").status_code == 404
        assert joel["client"].get(f"/links/workspace/{ws}").status_code in (403, 404)
        assert joel["client"].get("/workspaces").json() == []

    def test_link_detail_lists_individual_shares(self, acme):
        _, meena, _, link = self._setup(acme)
        joel = acme.add_user("joel", "VIEWER")
        meena["client"].post(f"/links/{link['id']}/shares", json={"user_id": joel["id"]})
        r = meena["client"].get(f"/links/{link['id']}/shares")
        assert r.status_code == 200
        row = r.json()[0]
        assert row["full_name"] == "Joel Tester" and row["email"] == joel["email"]
        assert row["shared_by_name"] == "Meena Tester"

    def test_owner_can_remove_a_share_and_viewer_loses_access(self, acme):
        _, meena, _, link = self._setup(acme)
        joel = acme.add_user("joel", "VIEWER")
        meena["client"].post(f"/links/{link['id']}/shares", json={"user_id": joel["id"]})
        assert meena["client"].delete(f"/links/{link['id']}/shares/{joel['id']}").status_code == 204
        assert joel["client"].get(f"/links/{link['id']}").status_code == 404
        assert joel["client"].get("/links/shared-with-me").json() == []

    def test_shared_with_me_hides_expired_shares_without_a_job(self, acme, su):
        _, meena, _, link = self._setup(acme)
        joel = acme.add_user("joel", "VIEWER")
        meena["client"].post(f"/links/{link['id']}/shares", json={"user_id": joel["id"]})
        assert len(joel["client"].get("/links/shared-with-me").json()) == 1
        su.cursor().execute("UPDATE link_shares SET expires_at = now() - interval '1 second'")
        assert joel["client"].get("/links/shared-with-me").json() == []

    def test_only_viewers_have_shared_with_me(self, acme):
        _, meena, _, _ = self._setup(acme)
        assert meena["client"].get("/links/shared-with-me").status_code == 403

    def test_share_candidates_hidden_from_viewers_and_non_owners(self, acme):
        coord, meena, ws, link = self._setup(acme)
        ravi = acme.add_user("ravi", "MEMBER")
        coord["client"].post(f"/workspaces/{ws}/members", json={"email": ravi["email"], "workspace_role": "MEMBER"})
        joel = acme.add_user("joel", "VIEWER")
        assert ravi["client"].get(f"/links/{link['id']}/share-candidates").status_code == 403
        assert joel["client"].get(f"/links/{link['id']}/share-candidates").status_code in (403, 404)
        assert coord["client"].get(f"/links/{link['id']}/share-candidates").status_code == 200


class TestShareVisibilityToLinkManagers:
    """Found in the browser: a Coordinator saw 'not shared with anyone' on a link a Member had shared."""

    def _setup(self, acme):
        coord = acme.add_user("arun", "COORDINATOR")
        meena = acme.add_user("meena", "MEMBER")
        ravi = acme.add_user("ravi", "MEMBER")
        ws = new_workspace(coord, "Diwali", [(meena, "MEMBER"), (ravi, "MEMBER")])
        link = meena["client"].post(
            "/links", json={"workspace_id": ws, "destination_url": "https://example.com/a"}
        ).json()
        return coord, meena, ravi, link

    def test_coordinator_sees_and_can_remove_a_members_share(self, acme):
        coord, meena, _, link = self._setup(acme)
        leela = acme.add_user("leela", "VIEWER")
        assert meena["client"].post(f"/links/{link['id']}/shares", json={"user_id": leela["id"]}).status_code == 201

        rows = coord["client"].get(f"/links/{link['id']}/shares").json()
        assert [r["email"] for r in rows] == [leela["email"]]
        assert rows[0]["shared_by_name"] == "Meena Tester"

        assert coord["client"].delete(f"/links/{link['id']}/shares/{leela['id']}").status_code == 204
        assert meena["client"].get(f"/links/{link['id']}/shares").json() == []
        assert leela["client"].get(f"/links/{link['id']}").status_code == 404

    def test_owner_sees_a_coordinators_share(self, acme):
        coord, meena, _, link = self._setup(acme)
        leela = acme.add_user("leela", "VIEWER")
        assert coord["client"].post(f"/links/{link['id']}/shares", json={"user_id": leela["id"]}).status_code == 201
        assert [r["email"] for r in meena["client"].get(f"/links/{link['id']}/shares").json()] == [leela["email"]]

    def test_picker_marks_someone_elses_existing_share_as_already_shared(self, acme):
        coord, meena, _, link = self._setup(acme)
        leela = acme.add_user("leela", "VIEWER")
        meena["client"].post(f"/links/{link['id']}/shares", json={"user_id": leela["id"]})
        rows = coord["client"].get(f"/links/{link['id']}/share-candidates", params={"search": "leela"}).json()
        assert rows[0]["eligible"] is False and "already" in rows[0]["reason"].lower()
        # and a duplicate share is refused
        assert coord["client"].post(f"/links/{link['id']}/shares", json={"user_id": leela["id"]}).status_code == 409

    def test_other_members_cannot_see_or_remove_shares_on_links_they_do_not_own(self, acme):
        _, meena, ravi, link = self._setup(acme)
        leela = acme.add_user("leela", "VIEWER")
        meena["client"].post(f"/links/{link['id']}/shares", json={"user_id": leela["id"]})
        assert ravi["client"].get(f"/links/{link['id']}/shares").json() == []
        assert ravi["client"].delete(f"/links/{link['id']}/shares/{leela['id']}").status_code == 403
        assert leela["client"].get(f"/links/{link['id']}").status_code == 200   # still shared
