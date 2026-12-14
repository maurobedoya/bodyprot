"""BodyProt desktop launcher: the entry point of the installed app (and of `python bodyprot_app.py`).

It runs the FastAPI backend, which also serves the built UI, on 127.0.0.1 and shows it in a native
window (pywebview: WebView2 on Windows, WKWebView on macOS). Without pywebview, or with --browser,
it opens the default browser instead and keeps running until Ctrl+C / the console is closed.

User data (runs, library, usage log, SQLite index, downloaded demo PDFs, optional .env) lives in a
per-user folder, never in the program folder:

    Windows  %LOCALAPPDATA%\\BodyProt
    macOS    ~/Library/Application Support/BodyProt
    Linux    $XDG_DATA_HOME/bodyprot  (~/.local/share/bodyprot)

Set BODYPROT_HOME to use another folder.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

APP_NAME = "BodyProt"
# A fixed port keeps the page's origin stable, so the API key and theme saved in the page persist.
PREFERRED_PORT = 47615


def frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def bundle_dir() -> Path:
    """Where the read-only app files are: PyInstaller's folder, or the repo when run from source."""
    if frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def user_dir() -> Path:
    if os.environ.get("BODYPROT_HOME"):
        return Path(os.environ["BODYPROT_HOME"]).expanduser()
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / APP_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "bodyprot"


def seed_demo(src: Path, dest: Path) -> None:
    """Copy the demo's small files (manifest, cached results) into the writable demo folder.
    Re-copied when the app ships a newer version; downloaded PDFs and caches are left alone."""
    if not src.is_dir():
        return
    dest.mkdir(parents=True, exist_ok=True)
    stamp_src = src / "VERSION"
    stamp_dst = dest / ".seed_version"
    version = stamp_src.read_text(encoding="utf-8").strip() if stamp_src.exists() else "dev"
    if stamp_dst.exists() and stamp_dst.read_text(encoding="utf-8").strip() == version and any(dest.rglob("manifest.json")):
        return
    subdirs = [d for d in src.iterdir() if d.is_dir()]
    if subdirs:
        # one folder per demo now: drop the files of the old single-demo layout so they don't shadow it
        for name in ("manifest.json", "results.json", "comparison.json", "corpus_dois.txt", "BENCHMARK.md"):
            (dest / name).unlink(missing_ok=True)
    for f in src.rglob("*"):
        if f.is_file() and f.name != "VERSION":
            target = dest / f.relative_to(src)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, target)
    stamp_dst.write_text(version, encoding="utf-8")


def configure_environment() -> Path:
    """Point the backend's settings at the user folder (env vars win over any .env)."""
    home = user_dir()
    (home / "data").mkdir(parents=True, exist_ok=True)
    base = bundle_dir()
    if frozen():
        seed_demo(base / "demo_seed", home / "demo")
        os.environ.setdefault("BODYPROT_STATIC_DIR", str(base / "frontend_dist"))
        os.environ.setdefault("TIKTOKEN_CACHE_DIR", str(base / "tiktoken_cache"))
        os.environ.setdefault("DEMO_DIR", str(home / "demo"))
        os.environ.setdefault("DATA_DIR", str(home / "data"))
        os.environ.setdefault("BODYPROT_ENV_FILE", str(home / ".env"))
    os.environ.setdefault("HOST", "127.0.0.1")
    return home


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def bodyprot_running(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1.5) as r:
            return bool(json.loads(r.read()).get("ok"))
    except Exception:
        return False


def pick_port(requested: int | None) -> tuple[int, bool]:
    """(port, already_running). Reuses a BodyProt that is already open on the preferred port."""
    port = requested or PREFERRED_PORT
    if port_free(port):
        return port, False
    if bodyprot_running(port):
        return port, True
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1], False


def wait_until_up(port: int, timeout: float = 60) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if bodyprot_running(port):
            return True
        time.sleep(0.25)
    return False


def main() -> int:
    ap = argparse.ArgumentParser(prog="bodyprot", description="BodyProt protein atlas")
    ap.add_argument("--browser", action="store_true", help="open in the default browser instead of an app window")
    ap.add_argument("--port", type=int, default=None, help=f"port (default {PREFERRED_PORT}, or a free one)")
    ap.add_argument("--no-open", action="store_true", help="only run the server")
    args = ap.parse_args()

    home = configure_environment()
    if sys.stdout is None or sys.stderr is None:  # windowed build: no console, log to a file
        log = open(home / "bodyprot.log", "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stdout or log
        sys.stderr = sys.stderr or log
    port, running = pick_port(args.port)
    url = f"http://127.0.0.1:{port}/"
    os.environ["CORS_ORIGINS"] = f"http://127.0.0.1:{port},http://localhost:{port}"

    if running:  # second launch: just show the one that is already running
        webbrowser.open(url)
        return 0

    # import after the environment is set: the backend reads its settings at import time
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import uvicorn

    from app.main import app

    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", log_config=None)
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    if not wait_until_up(port):
        print("BodyProt's server did not start.", file=sys.stderr)
        return 1
    print(f"BodyProt is running at {url}  (data: {home})")

    if args.no_open:
        thread.join()
        return 0

    if not args.browser:
        try:
            import webview  # pywebview

            webview.settings["ALLOW_DOWNLOADS"] = True
            webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
            webview.create_window(APP_NAME, url, width=1440, height=900, min_size=(960, 640))
            webview.start(private_mode=False, storage_path=str(home / "webview"))
            server.should_exit = True
            thread.join(timeout=5)
            return 0
        except Exception as exc:  # no pywebview / no WebView runtime: fall back to the browser
            print(f"App window unavailable ({exc.__class__.__name__}: {exc}); opening the browser.")

    webbrowser.open(url)
    print("Close this window or press Ctrl+C to quit BodyProt.")
    try:
        while thread.is_alive():
            thread.join(0.5)
    except KeyboardInterrupt:
        server.should_exit = True
        thread.join(timeout=5)
    return 0


if __name__ == "__main__":
    sys.exit(main())
