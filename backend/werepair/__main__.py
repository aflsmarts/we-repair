"""We Repair entry point.

    python -m werepair                 # desktop window (pywebview)
    python -m werepair --demo          # use the bundled sample Windows scan
    python -m werepair --server-only   # API + UI on http://127.0.0.1:<port>/ (for development/tests)
"""
from __future__ import annotations

import argparse
import logging
import os
import socket
import sys
import threading
import time
import webbrowser

from werepair import APP_NAME, __version__

log = logging.getLogger("werepair")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="werepair", description=f"{APP_NAME} {__version__}")
    p.add_argument("--demo", action="store_true", help="use the bundled sample Windows scan instead of this PC")
    p.add_argument("--server-only", action="store_true", help="run the local server without opening a window")
    p.add_argument("--port", type=int, default=0, help="port for the local server (default: random free port)")
    p.add_argument("--token", default=os.environ.get("WEREPAIR_TOKEN"), help="fixed API token (development only)")
    p.add_argument("--elevated-fix", metavar="REQUEST", help=argparse.SUPPRESS)
    p.add_argument("--debug", action="store_true")
    return p.parse_args(argv)


def _ensure_std_streams() -> None:
    """A windowed PyInstaller build has no console: sys.stdout/stderr are None, which breaks
    libraries that write to them. Point them at os.devnull (real logs go to the log file)."""
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))  # noqa: SIM115


def main(argv: list[str] | None = None) -> int:
    _ensure_std_streams()
    args = parse_args(argv)
    from werepair.core.logging_setup import setup_logging
    setup_logging(logging.DEBUG if args.debug else logging.INFO)

    if args.elevated_fix:  # we are the elevated UAC helper
        from werepair.fixes.elevation import elevated_main
        return elevated_main(args.elevated_fix)

    import uvicorn

    from werepair.api.app import create_app
    port = args.port or free_port()
    app = create_app(token=args.token, demo=args.demo)
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", ws="websockets", log_config=None)
    server = uvicorn.Server(config)
    url = f"http://127.0.0.1:{port}/"
    log.info("%s %s listening on %s%s", APP_NAME, __version__, url, " (demo data)" if args.demo else "")

    if args.server_only:
        server.run()
        return 0

    thread = threading.Thread(target=server.run, daemon=True, name="uvicorn")
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    try:
        import webview  # pywebview
        webview.create_window(APP_NAME, url, width=1280, height=820, min_size=(1000, 680))
        webview.start()
    except Exception as exc:  # noqa: BLE001 - no GUI toolkit available: fall back to the browser
        log.warning("Native window unavailable (%s); opening the default browser instead.", exc)
        webbrowser.open(url)
        try:
            thread.join()
        except KeyboardInterrupt:
            pass
    server.should_exit = True
    return 0


if __name__ == "__main__":
    sys.exit(main())
