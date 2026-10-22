import builtins
import os
import zipfile
from pathlib import Path

import pytest

from conftest import NOT_RUNNING, RUNNING, tree_hashes
from hero_editor import rules as R
from hero_editor import guard
from hero_editor.d2s import D2S
from hero_editor.guard import GameRunningError
from hero_editor.workspace import SaveRefused, Workspace


def _ws(env):
    return Workspace(env["settings"])


def test_load_is_readonly_and_staged(env):
    before = tree_hashes(env["saves"])
    st = _ws(env).stage_existing("Existing.d2s")
    assert tree_hashes(env["saves"]) == before
    assert st.path.is_file() and env["home"] in st.path.parents
    c = st.load()
    R.apply_edits(c, env["gd"], level=20)
    st.store(c)
    assert tree_hashes(env["saves"]) == before          # edits stay in staging


def test_commit_existing_full_pipeline(env):
    saves = env["saves"]
    before = tree_hashes(saves)
    ws = _ws(env)
    st = ws.stage_existing("Existing.d2s")
    c = st.load()
    R.apply_edits(c, env["gd"], level=42, gold=1234)
    R.complete_up_to_act(c, 0, 5)
    R.set_waypoints_all(c, 0, True)
    R.sync_progression(c)
    st.store(c)
    res = ws.commit(st.token, runner=NOT_RUNNING)
    after = tree_hashes(saves)
    changed = {k for k in before if before[k] != after.get(k)} | (set(after) - set(before))
    assert changed == {"Existing.d2s"}                   # .d2i + companions untouched
    c2 = D2S.parse((saves / "Existing.d2s").read_bytes())
    assert c2.get_stat("Level") == 42 and c2.header_level == 42 and c2.get_stat("Gold") == 1234
    assert c2.progression == 5 and c2.waypoint_mask(0) == (1 << 39) - 1
    # backup: whole folder, original bytes
    z = zipfile.ZipFile(res["backup"])
    assert sorted(z.namelist()) == sorted(before)
    assert z.read("SharedStashSoftCoreV2.d2i") == (saves / "SharedStashSoftCoreV2.d2i").read_bytes()
    import hashlib
    assert hashlib.sha256(z.read("Existing.d2s")).hexdigest() == before["Existing.d2s"]
    assert Path(res["backup"]).parent == env["settings"].backup_dir
    assert not any(p.name.endswith("d2rhe-tmp") for p in saves.iterdir())


def test_commit_new_character(env, template_bytes):
    ws = _ws(env)
    c = R.create_from_template(template_bytes, env["gd"], name="Warly", class_id=7, hardcore=True, mode=3)
    st = ws.stage_new(c)
    ws.commit(st.token, runner=NOT_RUNNING)
    c2 = D2S.parse((env["saves"] / "Warly.d2s").read_bytes())
    assert c2.class_name == "Warlock" and c2.hardcore and c2.mode == 3
    assert not (env["saves"] / "Warly.ma0").exists()     # no companions fabricated


def test_new_character_name_collision_refused(env, template_bytes):
    ws = _ws(env)
    c = R.create_from_template(template_bytes, env["gd"], name="existing", class_id=0, hardcore=False, mode=3)
    st = ws.stage_new(c)
    with pytest.raises(SaveRefused, match="already exists"):
        ws.commit(st.token, runner=NOT_RUNNING)


def test_refuses_when_d2r_running(env):
    saves = env["saves"]
    before = tree_hashes(saves)
    ws = _ws(env)
    st = ws.stage_existing("Existing.d2s")
    c = st.load()
    R.apply_edits(c, env["gd"], level=10)
    st.store(c)
    with pytest.raises(GameRunningError):
        ws.commit(st.token, runner=RUNNING)
    assert tree_hashes(saves) == before
    assert not env["settings"].backup_dir.exists() or not any(env["settings"].backup_dir.iterdir())


def test_guard_fails_closed_and_parses_tasklist():
    def boom():
        raise OSError("tasklist missing")
    with pytest.raises(GameRunningError):
        guard.ensure_not_running(boom)
    assert guard.is_game_running(RUNNING) is True
    assert guard.is_game_running(NOT_RUNNING) is False
    assert guard.is_game_running(lambda: '"D2R.exe.bak","1"') is False


def test_guard_real_windows_path_uses_tasklist(monkeypatch):
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd

        class R_:
            stdout = '"D2R.exe","4242","Console","1","100 K"'
        return R_()
    monkeypatch.setattr(guard.subprocess, "run", fake_run)
    monkeypatch.setattr(guard.os, "name", "nt")
    assert guard.is_game_running() is True
    assert seen["cmd"][:3] == ["tasklist", "/FI", "IMAGENAME eq D2R.exe"]


def test_refuses_if_changed_on_disk(env):
    ws = _ws(env)
    st = ws.stage_existing("Existing.d2s")
    f = env["saves"] / "Existing.d2s"
    c = D2S.parse(f.read_bytes())
    c.set_stat("Gold", 7)
    f.write_bytes(c.to_bytes())                         # "game saved in between"
    with pytest.raises(SaveRefused, match="changed on disk"):
        ws.commit(st.token, runner=NOT_RUNNING)


def test_path_traversal_refused(env, tmp_path):
    outside = tmp_path / "outside.d2s"
    outside.write_bytes((env["saves"] / "Existing.d2s").read_bytes())
    with pytest.raises(SaveRefused):
        _ws(env).stage_existing("../outside.d2s")
    with pytest.raises(SaveRefused):
        _ws(env).stage_existing("SharedStashSoftCoreV2.d2i")


def test_no_writes_outside_save_dir_and_home(env, template_bytes, monkeypatch):
    allowed = [env["saves"].resolve(), env["home"].resolve()]
    writes = []
    real_open = builtins.open
    real_replace = os.replace

    def spy_open(file, mode="r", *a, **k):
        if any(m in mode for m in "wax+"):
            writes.append(Path(file).resolve())
        return real_open(file, mode, *a, **k)

    def spy_replace(src, dst, *a, **k):
        writes.append(Path(dst).resolve())
        return real_replace(src, dst, *a, **k)

    monkeypatch.setattr(builtins, "open", spy_open)
    monkeypatch.setattr(os, "replace", spy_replace)
    ws = _ws(env)
    st = ws.stage_existing("Existing.d2s")
    c = st.load()
    R.apply_edits(c, env["gd"], level=33)
    st.store(c)
    ws.commit(st.token, runner=NOT_RUNNING)
    c = R.create_from_template(template_bytes, env["gd"], name="Other", class_id=2, hardcore=False, mode=2)
    ws.commit(ws.stage_new(c).token, runner=NOT_RUNNING)
    assert writes, "spy saw no writes"
    for w in writes:
        assert any(a == w or a in w.parents for a in allowed), w
    in_saves = {w.name for w in writes if env["saves"].resolve() in w.parents}
    assert in_saves <= {"Existing.d2s", ".Existing.d2s.d2rhe-tmp", "Other.d2s", ".Other.d2s.d2rhe-tmp"}


def test_readback_failure_restores_previous(env, monkeypatch):
    ws = _ws(env)
    f = env["saves"] / "Existing.d2s"
    original = f.read_bytes()
    st = ws.stage_existing("Existing.d2s")
    c = st.load()
    R.apply_edits(c, env["gd"], level=5)
    st.store(c)
    real_read = Path.read_bytes
    calls = {"n": 0}

    def flaky(self):
        if self == f.resolve():
            calls["n"] += 1
            if calls["n"] == 2:                 # 1st = pre-check, 2nd = read-back
                return b"garbage"
        return real_read(self)
    monkeypatch.setattr(Path, "read_bytes", flaky)
    with pytest.raises(SaveRefused):
        ws.commit(st.token, runner=NOT_RUNNING)
    monkeypatch.undo()
    assert f.read_bytes() == original
