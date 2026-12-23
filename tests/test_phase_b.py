"""
 Module 2 gaps to PRD v1.2 / Roles screens:
(bulk, reassign, owner-disabled filter, tags), C4/M3/M4 (change owner, activity),
(People: locked rows, shared viewers).
"""
import pytest

from conftest import new_workspace


def _link(client, ws, alias, dest="https://open.spotify.com/playlist/one", **extra):
    r = client.post("/links", json={"workspace_id": ws, "destination_url": dest, "custom_alias": alias, **extra})
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture()
def team(acme):
    coord = acme.add_user("arun", "COORDINATOR")
    meena = acme.add_user("meena", "MEMBER")
    ravi = acme.add_user("ravi", "MEMBER")
    joel = acme.add_user("joel", "VIEWER")
    ws = new_workspace(coord, "Diwali", members=[(meena, "MEMBER"), (ravi, "MEMBER"), (joel, "VIEWER")])
    return {"acme": acme, "coord": coord, "meena": meena, "ravi": ravi, "joel": joel, "ws": ws}



# change owner / reassign

class TestChangeOwner:
    def test_coordinator_changes_the_owner_and_the_old_owner_loses_edit_rights(self, team):
        link = _link(team["meena"]["client"], team["ws"], "owned-1")
        r = team["coord"]["client"].post(f"/links/{link['id']}/owner", json={"user_id": team["ravi"]["id"]})
        assert r.status_code == 200, r.text
        assert r.json()["created_by"] == team["ravi"]["id"] and r.json()["owner_name"].startswith("Ravi")
        assert team["meena"]["client"].patch(f"/links/{link['id']}", json={"title": "x"}).status_code == 403
        assert team["ravi"]["client"].patch(f"/links/{link['id']}", json={"title": "x"}).status_code == 200

    def test_members_cannot_change_owner(self, team):
        link = _link(team["meena"]["client"], team["ws"], "owned-2")
        r = team["meena"]["client"].post(f"/links/{link['id']}/owner", json={"user_id": team["ravi"]["id"]})
        assert r.status_code == 403

    def test_new_owner_must_be_an_active_member_of_the_workspace(self, team, acme):
        link = _link(team["meena"]["client"], team["ws"], "owned-3")
        outsider = acme.add_user("omar", "MEMBER")          # not in the workspace
        r = team["coord"]["client"].post(f"/links/{link['id']}/owner", json={"user_id": outsider["id"]})
        assert r.status_code == 422
        r = team["coord"]["client"].post(f"/links/{link['id']}/owner", json={"user_id": team["joel"]["id"]})
        assert r.status_code == 422                          # a Viewer cannot own links
        r = team["coord"]["client"].post(f"/links/{link['id']}/owner", json={"user_id": team["meena"]["id"]})
        assert r.status_code == 422                          # already the owner

    def test_candidates_list_has_names_and_emails_only_for_eligible_people(self, team):
        r = team["coord"]["client"].get(f"/links/workspace/{team['ws']}/owner-candidates")
        assert r.status_code == 200
        emails = {c["email"] for c in r.json()}
        assert team["meena"]["email"] in emails and team["ravi"]["email"] in emails
        assert team["joel"]["email"] not in emails
        assert team["meena"]["client"].get(f"/links/workspace/{team['ws']}/owner-candidates").status_code == 403

    def test_owner_disabled_filter_flag_and_reassign(self, team, acme):
        link = _link(team["meena"]["client"], team["ws"], "orphan-1")
        _link(team["ravi"]["client"], team["ws"], "healthy-1")
        assert acme.admin.patch(f"/admin/users/{team['meena']['id']}/disable").status_code == 200

        c = team["coord"]["client"]
        rows = c.get(f"/links/workspace/{team['ws']}").json()
        flags = {r["short_code"]: r["owner_disabled"] for r in rows}
        assert flags == {"orphan-1": True, "healthy-1": False}
        only = c.get(f"/links/workspace/{team['ws']}", params={"owner_disabled": "true"}).json()
        assert [r["short_code"] for r in only] == ["orphan-1"]

        r = c.post(f"/links/{link['id']}/owner", json={"user_id": team["ravi"]["id"]})
        assert r.status_code == 200
        assert c.get(f"/links/workspace/{team['ws']}", params={"owner_disabled": "true"}).json() == []



# activity (C4 / M3 / M4)

class TestActivity:
    def test_changes_are_logged_with_who_and_what(self, team):
        link = _link(team["meena"]["client"], team["ws"], "act-1", title="First")
        m = team["meena"]["client"]
        m.patch(f"/links/{link['id']}", json={"destination_url": "https://b.example/2", "title": "Second", "tags": ["social"]})
        team["coord"]["client"].post(f"/links/{link['id']}/owner", json={"user_id": team["ravi"]["id"]})
        team["ravi"]["client"].delete(f"/links/{link['id']}")
        team["ravi"]["client"].post(f"/links/{link['id']}/restore")

        r = team["coord"]["client"].get(f"/links/{link['id']}/activity")
        assert r.status_code == 200
        actions = [a["action"] for a in r.json()]
        assert actions[::-1] == ["created", "destination_changed", "title_changed", "tags_added",
                                 "owner_changed", "deleted", "restored"]
        by_action = {a["action"]: a for a in r.json()}
        assert by_action["destination_changed"]["details"] == {"from": "https://open.spotify.com/playlist/one",
                                                               "to": "https://b.example/2"}
        assert by_action["tags_added"]["details"] == {"tags": ["social"]}
        assert by_action["owner_changed"]["actor_name"].startswith("Arun")
        assert by_action["owner_changed"]["details"]["to"].startswith("Ravi")

    def test_shares_are_logged(self, team):
        link = _link(team["meena"]["client"], team["ws"], "act-2")
        outsider = team["acme"].add_user("sanjay", "VIEWER")
        m = team["meena"]["client"]
        assert m.post(f"/links/{link['id']}/shares", json={"user_id": outsider["id"]}).status_code == 201
        assert m.delete(f"/links/{link['id']}/shares/{outsider['id']}").status_code == 204
        actions = [a["action"] for a in m.get(f"/links/{link['id']}/activity").json()]
        assert actions[:2] == ["share_removed", "shared"]

    def test_a_member_on_someone_elses_link_and_a_viewer_get_403(self, team):
        link = _link(team["meena"]["client"], team["ws"], "act-3")
        assert team["ravi"]["client"].get(f"/links/{link['id']}/activity").status_code == 403
        assert team["joel"]["client"].get(f"/links/{link['id']}/activity").status_code == 403

    def test_activity_is_append_only_for_the_app_role_and_isolated_per_company(self, team, tenant_factory, app_conn):
        link = _link(team["meena"]["client"], team["ws"], "act-4")
        other = tenant_factory("globex.in")
        assert other.admin.get(f"/links/{link['id']}/activity").status_code in (403, 404)   # company B

        # Row-level security leaves no UPDATE / DELETE policy: both change 0 rows even for the owner.
        cur = app_conn.cursor()
        try:
            cur.execute("SELECT set_config('app.current_tenant_id', %s, true)", (link["tenant_id"],))
            cur.execute("SELECT set_config('app.current_user_id', %s, true)", (team["meena"]["id"],))
            cur.execute("SELECT set_config('app.current_user_role', 'MEMBER', true)")
            cur.execute("SELECT count(*) FROM link_activity")
            assert cur.fetchone()[0] >= 1                                    # the owner can read their link's history
            cur.execute("UPDATE link_activity SET action = 'tampered'")
            assert cur.rowcount == 0
            cur.execute("DELETE FROM link_activity")
            assert cur.rowcount == 0
        finally:
            app_conn.rollback()



# bulk actions + tags (C3)

class TestBulkAndTags:
    def test_bulk_trash_add_tag_and_change_owner(self, team):
        ids = [_link(team["meena"]["client"], team["ws"], f"bulk-{i}")["id"] for i in range(3)]
        c = team["coord"]["client"]

        r = c.post("/links/bulk", json={"action": "add_tag", "link_ids": ids, "tag": "Festive"})
        assert r.status_code == 200 and r.json()["done"] == 3 and r.json()["skipped"] == []
        assert all(row["tags"] == ["festive"] for row in c.get(f"/links/workspace/{team['ws']}").json())

        r = c.post("/links/bulk", json={"action": "change_owner", "link_ids": ids[:2], "user_id": team["ravi"]["id"]})
        assert r.json()["done"] == 2
        owners = {row["short_code"]: row["owner_name"] for row in c.get(f"/links/workspace/{team['ws']}").json()}
        assert owners["bulk-0"].startswith("Ravi") and owners["bulk-2"].startswith("Meena")

        r = c.post("/links/bulk", json={"action": "trash", "link_ids": ids})
        assert r.json()["done"] == 3
        assert c.get(f"/links/workspace/{team['ws']}").json() == []
        assert len(c.get(f"/links/workspace/{team['ws']}/trash").json()) == 3

    def test_bulk_reports_what_it_skipped(self, team):
        good = _link(team["meena"]["client"], team["ws"], "bulk-ok")["id"]
        other_ws = new_workspace(team["acme"].add_user("zed", "COORDINATOR"), "Elsewhere")
        z = team["acme"].users[f"zed@{team['acme'].domain}"]["client"]
        foreign = _link(z, other_ws, "bulk-foreign")["id"]
        r = team["coord"]["client"].post("/links/bulk", json={"action": "trash", "link_ids": [good, foreign]})
        assert r.json()["done"] == 1
        assert [s["link_id"] for s in r.json()["skipped"]] == [foreign]

    def test_members_cannot_use_bulk(self, team):
        link = _link(team["meena"]["client"], team["ws"], "bulk-m")["id"]
        r = team["meena"]["client"].post("/links/bulk", json={"action": "trash", "link_ids": [link]})
        assert r.status_code == 403

    def test_manage_tags_lists_renames_and_deletes_across_the_workspace(self, team):
        _link(team["meena"]["client"], team["ws"], "tag-one", tags=["social", "festive"])
        _link(team["ravi"]["client"], team["ws"], "tag-two", tags=["social"])
        c = team["coord"]["client"]
        tags = {t["tag"]: t["count"] for t in c.get(f"/links/workspace/{team['ws']}/tags").json()}
        assert tags == {"festive": 1, "social": 2}

        assert c.post(f"/links/workspace/{team['ws']}/tags/rename", json={"old": "social", "new": "instagram"}).json() == {"changed": 2}
        tags = {t["tag"]: t["count"] for t in c.get(f"/links/workspace/{team['ws']}/tags").json()}
        assert tags == {"festive": 1, "instagram": 2}

        assert c.post(f"/links/workspace/{team['ws']}/tags/delete", json={"tag": "festive"}).json() == {"changed": 1}
        assert [t["tag"] for t in c.get(f"/links/workspace/{team['ws']}/tags").json()] == ["instagram"]
        assert team["meena"]["client"].post(f"/links/workspace/{team['ws']}/tags/delete", json={"tag": "instagram"}).status_code == 403



# People page (C6)

class TestPeopleOverview:
    def test_locked_rows_and_option_b_viewers(self, team, acme):
        link = _link(team["meena"]["client"], team["ws"], "people-1")
        link2 = _link(team["meena"]["client"], team["ws"], "people-2")
        sanjay = acme.add_user("sanjay", "VIEWER")
        for lk in (link, link2):
            assert team["meena"]["client"].post(f"/links/{lk['id']}/shares", json={"user_id": sanjay["id"]}).status_code == 201
        # a workspace member who also holds a share is NOT listed under Option B
        assert team["meena"]["client"].post(f"/links/{link['id']}/shares", json={"user_id": team["joel"]["id"]}).status_code == 201

        r = team["coord"]["client"].get(f"/workspaces/{team['ws']}/people")
        assert r.status_code == 200, r.text
        body = r.json()
        roles = {p["role"]: p for p in body["locked"]}
        assert roles["COORDINATOR"]["is_you"] is True and "ADMIN" in roles
        assert [v["email"] for v in body["shared_viewers"]] == [sanjay["email"]]
        assert {l["short_code"] for l in body["shared_viewers"][0]["links"]} == {"people-1", "people-2"}
        assert body["shared_viewers"][0]["links"][0]["shared_by_name"].startswith("Meena")

    def test_remove_shares_clears_them_and_is_coordinator_only(self, team, acme):
        link = _link(team["meena"]["client"], team["ws"], "people-3")
        sanjay = acme.add_user("sanjay", "VIEWER")
        team["meena"]["client"].post(f"/links/{link['id']}/shares", json={"user_id": sanjay["id"]})

        assert team["meena"]["client"].delete(f"/workspaces/{team['ws']}/viewers/{sanjay['id']}/shares").status_code == 403
        assert team["coord"]["client"].delete(f"/workspaces/{team['ws']}/viewers/{sanjay['id']}/shares").status_code == 204
        assert team["coord"]["client"].get(f"/workspaces/{team['ws']}/people").json()["shared_viewers"] == []
        assert sanjay["client"].get("/links/shared-with-me").json() == []

    def test_people_overview_is_coordinator_only(self, team):
        assert team["meena"]["client"].get(f"/workspaces/{team['ws']}/people").status_code == 403
        assert team["joel"]["client"].get(f"/workspaces/{team['ws']}/people").status_code == 403
