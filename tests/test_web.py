import re

import pytest

from conftest import NOT_RUNNING, RUNNING
from hero_editor import __main__ as entry
from hero_editor.d2s import D2S
from hero_editor.webapp import create_app

BASE = "http://127.0.0.1:8765"


def _client(env, runner=NOT_RUNNING):
    app = create_app(env["settings"], tasklist_runner=runner)
    app.config["TESTING"] = True
    return app.test_client()


def _csrf(cl):
    html = cl.get("/", base_url=BASE).get_data(as_text=True)
    return re.search(r'name="csrf" value="([0-9a-f]+)"', html).group(1)


def test_binds_loopback_only():
    assert entry.HOST == "127.0.0.1"


def test_foreign_host_rejected(env):
    cl = _client(env)
    assert cl.get("/", base_url="http://evil.example:8765").status_code == 403
    assert cl.get("/", base_url=BASE).status_code == 200


def test_post_without_csrf_rejected(env):
    cl = _client(env)
    cl.get("/", base_url=BASE)
    assert cl.post("/create", data={"name": "Abc", "class_id": "0"}, base_url=BASE).status_code == 400


def test_index_lists_characters(env):
    html = _client(env).get("/", base_url=BASE).get_data(as_text=True)
    assert "Existing.d2s" in html and "Barbarian" in html


def test_view_readonly_page(env):
    html = _client(env).get("/view/Existing.d2s", base_url=BASE).get_data(as_text=True)
    assert "Read-only view" in html and "disabled" in html


def test_create_edit_save_flow(env):
    cl = _client(env)
    tok = _csrf(cl)
    r = cl.post("/create", data={"csrf": tok, "name": "Webby", "class_id": "7", "mode": "3",
                                 "hardcore": "0"}, base_url=BASE)
    assert r.status_code == 302
    edit_url = r.headers["Location"]
    token = edit_url.rstrip("/").split("/")[-1]
    assert cl.get(edit_url, base_url=BASE).status_code == 200
    r = cl.post(f"/edit/{token}/sheet", data={"csrf": tok, "level": "75", "strength": "200",
                                              "auto_points": "1"}, base_url=BASE)
    assert r.status_code == 302
    cl.post(f"/edit/{token}/quests", data={"csrf": tok, "diff": "0", "action": "up_to_act", "act": "5"}, base_url=BASE)
    cl.post(f"/edit/{token}/waypoints", data={"csrf": tok, "diff": "0", "action": "all"}, base_url=BASE)
    cl.post(f"/edit/{token}/difficulty", data={"csrf": tok, "diff": "1", "act": "0"}, base_url=BASE)
    assert not (env["saves"] / "Webby.d2s").exists()          # nothing written before Save
    r = cl.post(f"/edit/{token}/save", data={"csrf": tok}, base_url=BASE, follow_redirects=True)
    assert "Saved" in r.get_data(as_text=True)
    c = D2S.parse((env["saves"] / "Webby.d2s").read_bytes())
    assert (c.class_name, c.get_stat("Level"), c.get_stat("Strength")) == ("Warlock", 75, 200)
    assert c.progression == 5 and c.last_difficulty == (1, 0)


def test_web_save_refused_when_game_running(env):
    cl = _client(env, runner=RUNNING)
    tok = _csrf(cl)
    r = cl.post("/open", data={"csrf": tok, "filename": "Existing.d2s"}, base_url=BASE)
    token = r.headers["Location"].rstrip("/").split("/")[-1]
    r = cl.post(f"/edit/{token}/save", data={"csrf": tok}, base_url=BASE, follow_redirects=True)
    assert "Save refused" in r.get_data(as_text=True) and "D2R.exe is running" in r.get_data(as_text=True)


def test_locked_difficulty_rejected(env):
    cl = _client(env)
    tok = _csrf(cl)
    r = cl.post("/open", data={"csrf": tok, "filename": "Existing.d2s"}, base_url=BASE)
    token = r.headers["Location"].rstrip("/").split("/")[-1]
    r = cl.post(f"/edit/{token}/difficulty", data={"csrf": tok, "diff": "2", "act": "0"},
                base_url=BASE, follow_redirects=True)
    assert "not unlocked" in r.get_data(as_text=True)


def test_setup_redirect_when_unconfigured(env):
    env["settings"].configured = False
    r = _client(env).get("/", base_url=BASE)
    assert r.status_code == 302 and "/setup" in r.headers["Location"]
