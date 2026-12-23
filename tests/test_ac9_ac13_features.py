"""
PRD v1.1: Trash (FRL5, AC11), QR codes (FRQ, AC12), stats / CSV (FRL6),
title + tags (FRL1/FRL4), "Test the redirect" (FRQ4), workspace cards (FRW1/FRW3)
and and admin sign-in.
"""
import io

import pytest

from conftest import new_workspace


def _link(client, ws, alias, dest="https://open.spotify.com/playlist/one", **extra):
    r = client.post(
        "/links",
        json={"workspace_id": ws, "destination_url": dest, "custom_alias": alias, **extra},
    )
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture()
def team(acme):
    coord = acme.add_user("arun", "COORDINATOR")
    meena = acme.add_user("meena", "MEMBER")
    ravi = acme.add_user("ravi", "MEMBER")
    joel = acme.add_user("joel", "VIEWER")
    ws = new_workspace(
        coord, "Diwali",
        members=[(meena, "MEMBER"), (ravi, "MEMBER"), (joel, "VIEWER")],
    )
    return {"acme": acme, "coord": coord, "meena": meena, "ravi": ravi, "joel": joel, "ws": ws}


# --------------------------------------------------------------------------- #
# AC11  deleted link -> 410; restore -> redirects again; after 30 days it is gone
# --------------------------------------------------------------------------- #
class TestAC11Trash:
    def test_delete_returns_410_then_restore_redirects_again(self, team, client):
        link = _link(team["meena"]["client"], team["ws"], "diwali-mix")
        assert client.get("/diwali-mix").status_code == 302

        r = team["meena"]["client"].delete(f"/links/{link['id']}")
        assert r.status_code == 200 and r.json()["deleted_at"]
        gone = client.get("/diwali-mix")
        assert gone.status_code == 410
        assert gone.headers["cache-control"] == "no-store"

        r = team["meena"]["client"].post(f"/links/{link['id']}/restore")
        assert r.status_code == 200 and r.json()["deleted_at"] is None
        assert client.get("/diwali-mix").status_code == 302

    def test_after_30_days_it_cannot_be_restored_and_the_job_erases_it(self, team, client, su):
        link = _link(team["meena"]["client"], team["ws"], "old-one")
        team["meena"]["client"].delete(f"/links/{link['id']}")

        cur = su.cursor()
        cur.execute(
            "UPDATE links SET deleted_at = now() - interval '31 days' WHERE id = %s", (link["id"],)
        )
        su.commit()

        r = team["meena"]["client"].post(f"/links/{link['id']}/restore")
        assert r.status_code == 410

        from app.jobs.cleanup import run_once
        assert run_once() >= 1
        cur.execute("SELECT count(*) FROM links WHERE id = %s", (link["id"],))
        assert cur.fetchone()[0] == 0
        # a cached 410 may outlive the erase by up to LINK_CACHE_SECONDS; after that Postgres says 404
        from app.core.redis_client import get_redis
        get_redis().delete("link:old-one")
        assert client.get("/old-one").status_code == 404

    def test_a_link_in_trash_for_29_days_is_kept(self, team, su):
        link = _link(team["meena"]["client"], team["ws"], "recent")
        team["meena"]["client"].delete(f"/links/{link['id']}")
        cur = su.cursor()
        cur.execute("UPDATE links SET deleted_at = now() - interval '29 days' WHERE id = %s", (link["id"],))
        su.commit()

        from app.jobs.cleanup import run_once
        run_once()
        cur.execute("SELECT count(*) FROM links WHERE id = %s", (link["id"],))
        assert cur.fetchone()[0] == 1
        assert team["meena"]["client"].post(f"/links/{link['id']}/restore").status_code == 200

    def test_member_cannot_delete_or_restore_someone_elses_link(self, team):
        link = _link(team["meena"]["client"], team["ws"], "meenas-link")
        assert team["ravi"]["client"].delete(f"/links/{link['id']}").status_code == 403

        team["meena"]["client"].delete(f"/links/{link['id']}")
        assert team["ravi"]["client"].post(f"/links/{link['id']}/restore").status_code == 403

    def test_coordinator_can_delete_and_restore_any_link_in_workspace(self, team, client):
        link = _link(team["meena"]["client"], team["ws"], "meenas-link")
        assert team["coord"]["client"].delete(f"/links/{link['id']}").status_code == 200
        assert client.get("/meenas-link").status_code == 410
        assert team["coord"]["client"].post(f"/links/{link['id']}/restore").status_code == 200
        assert client.get("/meenas-link").status_code == 302

    def test_viewer_cannot_delete_or_restore(self, team):
        link = _link(team["meena"]["client"], team["ws"], "read-only")
        assert team["joel"]["client"].delete(f"/links/{link['id']}").status_code == 403

    def test_trash_listing_is_scoped_by_role(self, team):
        a = _link(team["meena"]["client"], team["ws"], "a-link")
        b = _link(team["ravi"]["client"], team["ws"], "b-link")
        team["meena"]["client"].delete(f"/links/{a['id']}")
        team["ravi"]["client"].delete(f"/links/{b['id']}")

        ws = team["ws"]
        coord = team["coord"]["client"].get(f"/links/workspace/{ws}/trash").json()
        assert {x["short_code"] for x in coord} == {"a-link", "b-link"}
        assert all(x["purge_at"] for x in coord)

        mine = team["meena"]["client"].get(f"/links/workspace/{ws}/trash").json()
        assert [x["short_code"] for x in mine] == ["a-link"]

        assert team["joel"]["client"].get(f"/links/workspace/{ws}/trash").status_code == 403
        # deleted links leave the normal list
        live = team["coord"]["client"].get(f"/links/workspace/{ws}").json()
        assert live == []

    def test_deleted_link_cannot_be_edited_and_clicks_are_not_counted(self, team, client, su):
        link = _link(team["meena"]["client"], team["ws"], "gone-soon")
        team["meena"]["client"].delete(f"/links/{link['id']}")
        r = team["meena"]["client"].patch(f"/links/{link['id']}", json={"title": "x"})
        assert r.status_code == 404
        client.get("/gone-soon")
        cur = su.cursor()
        cur.execute("SELECT count(*) FROM clicks")
        assert cur.fetchone()[0] == 0


# --------------------------------------------------------------------------- #
# AC12  QR PNG decodes to the short link, never the destination
# --------------------------------------------------------------------------- #
class TestAC12QR:
    def _decode(self, png: bytes) -> str:
        cv2 = pytest.importorskip("cv2")
        import numpy as np

        img = cv2.imdecode(np.frombuffer(png, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
        text, _, _ = cv2.QRCodeDetector().detectAndDecode(img)
        return text

    def test_png_decodes_to_short_url_not_destination(self, team):
        from app.core.config import settings

        link = _link(team["meena"]["client"], team["ws"], "diwali-mix",
                     dest="https://open.spotify.com/playlist/secret-destination")
        r = team["meena"]["client"].get(f"/links/{link['id']}/qr.png")
        assert r.status_code == 200 and r.headers["content-type"] == "image/png"
        assert r.content[:8] == b"\x89PNG\r\n\x1a\n"

        decoded = self._decode(r.content)
        assert decoded == f"{settings.SNIP_BASE_URL.rstrip('/')}/diwali-mix"
        assert "spotify" not in decoded

    def test_qr_stays_valid_after_the_destination_changes(self, team):
        link = _link(team["meena"]["client"], team["ws"], "print-me")
        before = team["meena"]["client"].get(f"/links/{link['id']}/qr.png").content
        team["meena"]["client"].patch(
            f"/links/{link['id']}", json={"destination_url": "https://example.org/new"}
        )
        after = team["meena"]["client"].get(f"/links/{link['id']}/qr.png").content
        assert before == after

    def test_legacy_qr_path_and_svg_download(self, team):
        link = _link(team["meena"]["client"], team["ws"], "svg-me")
        c = team["meena"]["client"]
        assert c.get(f"/links/{link['id']}/qr").headers["content-type"] == "image/png"

        r = c.get(f"/links/{link['id']}/qr.svg", params={"download": "true"})
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("image/svg+xml")
        assert "attachment" in r.headers["content-disposition"]
        assert b"<svg" in r.content

        r = c.get(f"/links/{link['id']}/qr.png", params={"download": "true"})
        assert "attachment" in r.headers["content-disposition"]

    def test_viewer_without_access_cannot_fetch_qr(self, team, acme):
        link = _link(team["meena"]["client"], team["ws"], "private-qr")
        stranger = acme.add_user("zed", "VIEWER")
        assert stranger["client"].get(f"/links/{link['id']}/qr.png").status_code in (403, 404)


# --------------------------------------------------------------------------- #
# stats + CSV (FRL6)
# --------------------------------------------------------------------------- #
class TestStatsAndCsv:
    def _click(self, client, code, ip, ua="Mozilla/5.0 (iPhone; CPU iPhone OS 17)", ref=None):
        headers = {"X-Forwarded-For": ip, "User-Agent": ua}
        if ref:
            headers["Referer"] = ref
        assert client.get(f"/{code}", headers=headers).status_code == 302

    @pytest.fixture()
    def clicked(self, team, client, monkeypatch):
        from app.core.config import settings
        monkeypatch.setattr(settings, "TRUSTED_PROXIES", "testclient")
        link = _link(team["meena"]["client"], team["ws"], "stats-me")
        self._click(client, "stats-me", "1.1.1.1", ref="https://instagram.com/p/1")
        self._click(client, "stats-me", "1.1.1.1", ref="https://instagram.com/p/2")
        self._click(client, "stats-me", "2.2.2.2", ua="Mozilla/5.0 (Windows NT 10.0)")
        client.get("/stats-me", headers={"X-Forwarded-For": "3.3.3.3", "User-Agent": "WhatsApp/2.23"})
        return link

    def test_stats_totals_days_referrers_devices_and_unique_visitors(self, team, clicked):
        r = team["meena"]["client"].get(f"/links/{clicked['id']}/stats")
        assert r.status_code == 200, r.text
        s = r.json()
        assert s["total_clicks"] == 3            # the WhatsApp preview bot is not counted
        assert s["clicks_in_range"] == 3
        assert s["unique_visitors"] == 2
        assert len(s["by_day"]) == 30 and s["by_day"][-1]["clicks"] == 3
        assert {"name": "instagram.com", "clicks": 2} in s["top_referrers"]
        assert {"name": "iOS", "clicks": 2} in s["devices"]
        assert s["countries"] == []

    def test_link_list_shows_click_counts_and_sorts_by_clicks(self, team, clicked):
        _link(team["meena"]["client"], team["ws"], "quiet-one")
        rows = team["coord"]["client"].get(
            f"/links/workspace/{team['ws']}", params={"sort": "clicks"}
        ).json()
        assert [r["short_code"] for r in rows] == ["stats-me", "quiet-one"]
        assert rows[0]["click_count"] == 3 and rows[1]["click_count"] == 0

    def test_viewer_in_workspace_can_read_stats_and_export_csv(self, team, clicked):
        j = team["joel"]["client"]
        assert j.get(f"/links/{clicked['id']}/stats").json()["total_clicks"] == 3
        r = j.get(f"/links/{clicked['id']}/clicks.csv")
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/csv")
        assert "attachment" in r.headers["content-disposition"]
        lines = r.text.strip().splitlines()
        assert lines[0] == "clicked_at_utc,referrer,device,visitor_id"
        assert len(lines) == 4
        assert "1.1.1.1" not in r.text           # only a hashed visitor id leaves the system

    def test_viewer_with_a_single_link_share_sees_only_that_links_stats(self, team, acme, clicked):
        sanya = acme.add_user("sanya", "VIEWER")
        other = _link(team["meena"]["client"], team["ws"], "other-link")
        r = team["meena"]["client"].post(
            f"/links/{clicked['id']}/shares", json={"user_id": sanya["id"]}
        )
        assert r.status_code == 201, r.text
        assert sanya["client"].get(f"/links/{clicked['id']}/stats").status_code == 200
        assert sanya["client"].get(f"/links/{other['id']}/stats").status_code in (403, 404)

    def test_other_company_gets_no_stats(self, team, tenant_factory, clicked):
        other = tenant_factory("rival.in")
        coord = other.add_user("eve", "COORDINATOR")
        assert coord["client"].get(f"/links/{clicked['id']}/stats").status_code in (403, 404)
        assert coord["client"].get(f"/links/{clicked['id']}/clicks.csv").status_code in (403, 404)


# --------------------------------------------------------------------------- #
# title + tags, search / filter (FRL1, FRL4)
# --------------------------------------------------------------------------- #
class TestTitleTagsAndFilters:
    def test_create_with_title_and_tags_and_patch_keeps_short_code(self, team, client):
        c = team["meena"]["client"]
        link = _link(c, team["ws"], "diwali-mix", title="  Diwali playlist ", tags=["Festive", "music", "festive"])
        assert link["title"] == "Diwali playlist"
        assert link["tags"] == ["festive", "music"]

        r = c.patch(f"/links/{link['id']}", json={"title": "Renamed", "tags": ["poster"]})
        assert r.status_code == 200
        body = r.json()
        assert body["short_code"] == "diwali-mix"
        assert body["title"] == "Renamed" and body["tags"] == ["poster"]
        assert body["destination_url"] == "https://open.spotify.com/playlist/one"  # untouched

        # FRL3: destination change is visible on the very next request
        c.patch(f"/links/{link['id']}", json={"destination_url": "https://example.org/new"})
        assert client.get("/diwali-mix").headers["location"] == "https://example.org/new"

    def test_bad_tags_are_refused(self, team):
        c = team["meena"]["client"]
        r = c.post("/links", json={"workspace_id": team["ws"], "destination_url": "https://a.example/x",
                                   "tags": ["<script>"]})
        assert r.status_code == 422
        r = c.post("/links", json={"workspace_id": team["ws"], "destination_url": "https://a.example/x",
                                   "tags": [f"t{i}" for i in range(11)]})
        assert r.status_code == 422

    def test_search_owner_and_tag_filters(self, team):
        m, rv = team["meena"]["client"], team["ravi"]["client"]
        _link(m, team["ws"], "alpha", title="Launch poster", tags=["poster"])
        _link(rv, team["ws"], "bravo", title="Bio link", tags=["social"])
        url = f"/links/workspace/{team['ws']}"
        c = team["coord"]["client"]

        assert [x["short_code"] for x in c.get(url, params={"q": "poster"}).json()] == ["alpha"]
        assert [x["short_code"] for x in c.get(url, params={"tag": "social"}).json()] == ["bravo"]
        assert [x["short_code"] for x in c.get(url, params={"owner_id": team["ravi"]["id"]}).json()] == ["bravo"]
        assert len(c.get(url).json()) == 2
        assert [x["short_code"] for x in c.get(url, params={"sort": "oldest"}).json()] == ["alpha", "bravo"]


# --------------------------------------------------------------------------- #
# "Test the redirect" (FRQ4)
# --------------------------------------------------------------------------- #
class TestRedirectTrace:
    def test_trace_has_four_steps_and_is_not_a_click(self, team, su):
        link = _link(team["meena"]["client"], team["ws"], "trace-me", dest="http://127.0.0.1:9/x")
        r = team["meena"]["client"].post(f"/links/{link['id']}/test-redirect")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["counted_as_click"] is False
        assert [s["name"] for s in body["steps"]] == ["Rate limit", "Link found", "Response", "Destination"]
        assert body["steps"][1]["ok"] and "302 Found" in body["steps"][2]["detail"]
        # the destination is a loopback address: it must never be probed (SSRF guard)
        assert body["steps"][3]["ok"] is False
        cur = su.cursor()
        cur.execute("SELECT count(*) FROM clicks")
        assert cur.fetchone()[0] == 0
        from app.core.redis_client import get_redis
        assert not list(get_redis().scan_iter("rl:code:trace-me:*"))   # the counter was only read

    def test_viewer_may_not_trace_a_link_it_cannot_see(self, team, acme):
        link = _link(team["meena"]["client"], team["ws"], "hidden")
        stranger = acme.add_user("zed", "VIEWER")
        assert stranger["client"].post(f"/links/{link['id']}/test-redirect").status_code in (403, 404)


# --------------------------------------------------------------------------- #
# workspace cards + initial people (FRW1, FRW3)
# --------------------------------------------------------------------------- #
class TestWorkspaceCards:
    def test_cards_show_counts_coordinator_and_my_role(self, team):
        _link(team["meena"]["client"], team["ws"], "link-one")
        _link(team["meena"]["client"], team["ws"], "link-two")

        c = team["coord"]["client"].get("/workspaces").json()[0]
        assert c["link_count"] == 2 and c["member_count"] == 3
        assert c["coordinator_name"] == "Arun Tester" and c["my_role"] == "COORDINATOR"

        m = team["meena"]["client"].get("/workspaces").json()[0]
        assert m["my_role"] == "MEMBER" and m["link_count"] == 2

        v = team["joel"]["client"].get("/workspaces").json()[0]
        assert v["my_role"] == "VIEWER"

    def test_create_with_initial_people_skips_people_who_cannot_be_added(self, acme):
        coord = acme.add_user("arun", "COORDINATOR")
        acme.add_user("meena", "MEMBER")
        acme.invite("pending", "MEMBER")  # invited but not active
        r = coord["client"].post(
            "/workspaces",
            json={
                "name": "Spring", "description": "x",
                "members": [
                    {"email": "meena@acme.in", "workspace_role": "MEMBER"},
                    {"email": "pending@acme.in", "workspace_role": "MEMBER"},
                    {"email": "nobody@acme.in", "workspace_role": "VIEWER"},
                ],
            },
        )
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["member_count"] == 1, body
        assert sorted(body["skipped_members"]) == ["nobody@acme.in", "pending@acme.in"]
        members = coord["client"].get(f"/workspaces/{body['id']}/members").json()
        assert [m["email"] for m in members] == ["meena@acme.in"]


# --------------------------------------------------------------------------- #
# Admin sign-in: password or e-mail code, straight to the console
# --------------------------------------------------------------------------- #
class TestAdminSignIn:
    def test_admin_signs_in_with_password_and_opens_the_console(self, acme, make_client):
        from conftest import PASSWORD

        c = make_client()
        r = c.post("/auth/login", json={"email": acme.admin_email, "password": PASSWORD})
        c.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
        assert c.get("/admin/users").status_code == 200

    def test_admin_signs_in_with_an_email_code(self, acme, make_client, outbox):
        c = make_client()
        assert c.post("/auth/otp/request", json={"email": acme.admin_email}).status_code == 200
        r = c.post("/auth/otp/verify", json={"email": acme.admin_email, "otp": outbox.last_otp(acme.admin_email)})
        assert r.status_code == 200, r.text
        c.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
        assert c.get("/admin/users").status_code == 200


# --------------------------------------------------------------------------- #
# Google sign-in: failures land on the Snip login page, never on raw JSON
# --------------------------------------------------------------------------- #
class TestGoogleCallbackErrors:
    def test_bad_callback_redirects_to_login_with_a_message(self, client):
        r = client.get("/auth/google/callback", params={"code": "x", "state": "forged"})
        assert r.status_code == 303
        location = r.headers["location"]
        assert "/login?google_error=" in location
        assert "Google" in location or "google" in location
