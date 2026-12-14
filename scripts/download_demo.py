"""Command-line twin of the app's "Download papers" button.

    python scripts/download_demo.py                 # demo 1, default subset
    python scripts/download_demo.py --demo k2p      # another demo (folder name under demo/)
    python scripts/download_demo.py --all           # every demo
    python scripts/download_demo.py --full          # all papers of a demo, not just the default subset

PDFs go to demo/<id>/pdfs/ and parsed text to demo/<id>/cache/ (both gitignored).
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.services import demo  # noqa: E402


def fetch(did: str, subset: str) -> None:
    print(f"== {did}", flush=True)
    demo.start_download(subset, did)  # type: ignore[arg-type]
    last = None
    while True:
        job = demo.job_of(did).snapshot()
        line = f"{job.get('phase')}: {job.get('done', 0)}/{job.get('total', 0)}"
        if line != last:
            print(line, flush=True)
            last = line
        if not job.get("running"):
            break
        time.sleep(1)
    for f in job.get("failed", []):
        print("failed:", f["id"], f["error"])
    if job.get("phase") == "error":
        sys.exit(f"error: {job.get('error')}")
    print(f"ready: {job.get('papers')} papers, {job.get('token_count'):,} tokens")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", action="store_true", help="download all papers, not just the default subset")
    ap.add_argument("--demo", help=f"demo folder id (one of: {', '.join(demo.demo_ids())}); demo 1 by default")
    ap.add_argument("--all", action="store_true", help="download every demo")
    args = ap.parse_args()
    subset = "full" if args.full else "default"
    for did in demo.demo_ids() if args.all else [demo.resolve_id(args.demo)]:
        fetch(did, subset)


if __name__ == "__main__":
    main()
