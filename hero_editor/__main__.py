"""python -m hero_editor  -> local web UI on http://127.0.0.1:<port>/"""
from __future__ import annotations

import argparse
import threading
import webbrowser

from . import APP_NAME
from .webapp import create_app

HOST = "127.0.0.1"   # loopback only - never 0.0.0.0


def main() -> None:
    ap = argparse.ArgumentParser(description=f"{APP_NAME} (offline, local only)")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind((HOST, a.port))
        except OSError:
            print(f"Port {a.port} is already in use - is the editor already running?\n"
                  f"Open http://{HOST}:{a.port}/ in your browser, or start it on another port: run.bat --port 8766")
            raise SystemExit(2)
    app = create_app()
    url = f"http://{HOST}:{a.port}/"
    if not a.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    print(f"{APP_NAME} running at {url}  (Ctrl+C to stop)")
    app.run(host=HOST, port=a.port, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
