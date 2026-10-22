"""v1.0.0: security checks for the public release (loopback only, CSRF / cross-site protection,
security headers, path handling, no dangerous calls, no private or game files in the package)."""
import ast
import re
from pathlib import Path

import pytest

from conftest import NOT_RUNNING
from test_m3 import BASE, _csrf
from hero_editor import __version__

ROOT = Path(__file__).resolve().parents[1]


def _app(env):
    from hero_editor.webapp import create_app
    app = create_app(env["settings"], tasklist_runner=NOT_RUNNING)
    app.config["TESTING"] = True
    return app


def test_release_version():
    assert __version__ == "1.0.1"


def test_loopback_only_and_debug_off():
    src = (ROOT / "hero_editor" / "__main__.py").read_text("utf-8")
    assert 'HOST = "127.0.0.1"' in src and "debug=False" in src and "0.0.0.0" not in src.split("#")[0]
    tree = ast.parse(src)
    runs = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "run"]
    assert runs and all(any(k.arg == "host" and getattr(k.value, "id", "") == "HOST" for k in r.keywords) for r in runs)


def test_foreign_host_header_refused(env):
    cl = _app(env).test_client()
    assert cl.get("/", base_url="http://evil.example:8765").status_code == 403
    assert cl.get("/", base_url="http://127.0.0.1.evil.example/").status_code == 403
    assert cl.get("/", base_url=BASE).status_code == 200


def test_post_without_session_token_refused(env):
    cl = _app(env).test_client()          # no session cookie at all (like a cross-site form)
    for url in ("/setup", "/open", "/create", "/extract"):
        assert cl.post(url, data={"filename": "Existing.d2s", "csrf": ""}, base_url=BASE).status_code == 400, url
        assert cl.post(url, data={"filename": "Existing.d2s"}, base_url=BASE).status_code == 400, url


def test_wrong_token_and_foreign_origin_refused(env):
    cl = _app(env).test_client()
    tok = _csrf(cl)
    assert cl.post("/open", data={"csrf": "x" * 32, "filename": "Existing.d2s"}, base_url=BASE).status_code == 400
    r = cl.post("/open", data={"csrf": tok, "filename": "Existing.d2s"}, base_url=BASE,
                headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    r = cl.post("/open", data={"csrf": tok, "filename": "Existing.d2s"}, base_url=BASE,
                headers={"Referer": "https://evil.example/page"})
    assert r.status_code == 403
    r = cl.post("/open", data={"csrf": tok, "filename": "Existing.d2s"}, base_url=BASE,
                headers={"Origin": "http://127.0.0.1:8765"})
    assert r.status_code == 302 and "/edit/" in r.headers["Location"]


def test_security_headers_and_cookie(env):
    cl = _app(env).test_client()
    r = cl.get("/", base_url=BASE)
    csp = r.headers["Content-Security-Policy"]
    assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp and "form-action 'self'" in csp
    assert r.headers["X-Frame-Options"] == "DENY" and r.headers["X-Content-Type-Options"] == "nosniff"
    cookie = r.headers.get("Set-Cookie", "")
    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie


def test_request_body_limit(env):
    app = _app(env)
    cl = app.test_client()
    tok = _csrf(cl)
    r = cl.post("/open", data={"csrf": tok, "filename": "x" * (2 * 1024 * 1024)}, base_url=BASE)
    assert r.status_code == 413


@pytest.mark.parametrize("path", ["/view/..%2F..%2Fsecret.key", "/view/../Existing.d2s", "/view/Existing.ma0",
                                  "/view/%2Fetc%2Fpasswd", "/edit/..%2Fhome", "/edit/abc.def",
                                  "/art/skills/..%2F..%2Fsecret.key", "/art/../../secret.key"])
def test_path_traversal_refused(env, path):
    cl = _app(env).test_client()
    assert cl.get(path, base_url=BASE, follow_redirects=True).status_code in (400, 404)


def test_open_refuses_paths_outside_save_folder(env):
    cl = _app(env).test_client()
    tok = _csrf(cl)
    for bad in ("../x.d2s", "..\\x.d2s", "/etc/passwd", "Existing.ma0", "sub/../../Existing.d2s"):
        r = cl.post("/open", data={"csrf": tok, "filename": bad}, base_url=BASE)
        assert r.status_code == 302 and "/edit/" not in r.headers["Location"], bad


def test_no_dangerous_calls_in_source():
    bad = re.compile(r"shell\s*=\s*True|\beval\(|\bexec\(|pickle|marshal\.loads|yaml\.load|os\.system|"
                     r"__import__\(|extractall\(")
    for p in (ROOT / "hero_editor").rglob("*.py"):
        text = p.read_text("utf-8")
        assert not bad.search(text), p
    guard = (ROOT / "hero_editor" / "guard.py").read_text("utf-8")
    assert '["tasklist", "/FI"' in guard                                   # argument list, no shell


def test_package_has_no_private_or_game_files():
    names = [p.relative_to(ROOT).as_posix() for p in ROOT.rglob("*") if p.is_file()
             and ".venv" not in p.parts and ".git" not in p.parts and "__pycache__" not in p.parts
             and ".pytest_cache" not in p.parts]
    assert not [n for n in names if re.search(r"\.(dc6|dcc|dat|pl2|sprite|mpq|casc|key|pem|env|log)$", n, re.I)
                and not n.endswith("secret.key")]
    saves = sorted(n for n in names if n.endswith(".d2s"))
    assert saves == ["hero_editor/vendor/horadric/data/template.d2s",
                     "tests/fixtures/Warlock_v105.d2s", "tests/fixtures/barbclassic_v105.d2s",
                     "tests/fixtures/barbexp_v105.d2s", "tests/fixtures/barbrotw_v105.d2s",
                     "tests/fixtures/d2s-rs/ChaosSC.d2s", "tests/fixtures/d2s-rs/Roka.d2s",
                     "tests/fixtures/d2s-rs/Soska.d2s"]
    personal = re.compile(r"stick|DESKTOP-|C:\\\\Users\\\\(?!<you>|you)[A-Za-z]|/workspace/|/tmp/d2rdev|/home/box|"
                          r"PoundPuppy|PissPound", re.I)
    for n in names:
        if n == "tests/test_security.py":
            continue
        if n.endswith((".py", ".md", ".txt", ".bat", ".sh", ".html", ".css", ".js", ".json", ".cfg", ".toml")):
            text = (ROOT / n).read_text("utf-8", errors="replace")
            hits = [m.group(0) for m in personal.finditer(text)
                    if not re.search(r"(sticky|stick figure|sticks out)", text[max(0, m.start() - 2):m.end() + 9], re.I)]
            assert not hits, (n, hits[:3])


def test_bat_files_use_crlf_and_pinned_requirements():
    for p in ROOT.glob("*.bat"):
        b = p.read_bytes()
        assert b.count(b"\n") == b.count(b"\r\n") > 0, p.name
    for line in (ROOT / "requirements.txt").read_text("utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            assert "==" in line, line
