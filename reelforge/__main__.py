"""Start ReelForge: ``python -m reelforge`` (server + background worker)."""

from __future__ import annotations

import argparse
import logging
import sys
import threading
import time
import webbrowser

from .config import get_settings
from .security import is_loopback_host


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="ReelForge - local AI reel studio")
    ap.add_argument("--host", help="Bind address (default 127.0.0.1)")
    ap.add_argument("--port", type=int, help="Port (default 8000)")
    ap.add_argument("--no-browser", action="store_true", help="Do not open the browser")
    ap.add_argument("--no-worker", action="store_true", help="Do not start the background worker")
    args = ap.parse_args(argv)

    env = get_settings()
    if args.host:
        env.host = args.host
    if args.port:
        env.port = args.port
    if args.no_worker:
        env.autostart_worker = False
    if not is_loopback_host(env.host) and not env.allow_lan:
        print(f"Refusing to listen on '{env.host}': ReelForge has no login and must stay on this computer.\n"
              "Use 127.0.0.1 (default). If you really want LAN access, set RF_ALLOW_LAN=true in .env.",
              file=sys.stderr)
        return 2
    env.ensure_dirs()

    import uvicorn

    from .api.app import create_app

    app = create_app(env)
    url = env.base_url
    print(f"\n  ReelForge is starting on {url}\n  Projects folder: {env.projects_path}\n  Press Ctrl+C to stop.\n")
    if env.open_browser and not args.no_browser:
        def _open() -> None:
            time.sleep(1.5)
            try:
                webbrowser.open(url)
            except Exception:
                pass
        threading.Thread(target=_open, daemon=True).start()
    logging.getLogger("uvicorn.error").setLevel(logging.INFO)
    uvicorn.run(app, host=env.host, port=env.port, log_level="warning", access_log=False,
                timeout_graceful_shutdown=5)
    return 0


if __name__ == "__main__":
    sys.exit(main())
