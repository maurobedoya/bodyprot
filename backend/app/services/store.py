from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.models.schema import CorpusState, ExtractionResult


_DB: Path | None = None


def _db_path() -> Path:
    """The SQLite index. SQLite cannot lock files reliably on a Windows drive seen from WSL
    (/mnt/c, /mnt/d), least of all inside a Dropbox folder, where commits fail with "disk I/O
    error". There the index lives on the Linux side (~/.local/share/bodyprot), copied over once
    from data/. Run results are also written as JSON under data/runs, which stay the source of truth.
    """
    global _DB
    if _DB is None:
        data = get_settings().data_dir
        path = data / "bodyprot.sqlite3"
        if str(data.resolve()).startswith("/mnt/"):
            local = Path.home() / ".local" / "share" / "bodyprot" / "bodyprot.sqlite3"
            local.parent.mkdir(parents=True, exist_ok=True)
            if not local.exists() and path.exists():
                try:
                    src = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
                    dst = sqlite3.connect(local)
                    src.backup(dst)
                    dst.close()
                    src.close()
                except sqlite3.Error:
                    logging.getLogger(__name__).exception("could not copy %s; starting a new index", path)
            path = local
        _DB = path
    return _DB


def init_db() -> None:
    path = _db_path()
    conn = sqlite3.connect(path)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS corpora (
            corpus_id TEXT PRIMARY KEY,
            payload TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS runs (
            run_id TEXT PRIMARY KEY,
            corpus_id TEXT,
            payload TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.commit()
    conn.close()


def save_corpus(state: CorpusState) -> CorpusState:
    init_db()
    conn = sqlite3.connect(_db_path())
    conn.execute(
        "INSERT OR REPLACE INTO corpora(corpus_id, payload, created_at) VALUES (?, ?, ?)",
        (
            state.corpus_id,
            state.model_dump_json(),
            datetime.now(timezone.utc).isoformat(),
        ),
    )
    conn.commit()
    conn.close()
    return state


def get_corpus(corpus_id: str) -> CorpusState | None:
    init_db()
    conn = sqlite3.connect(_db_path())
    row = conn.execute(
        "SELECT payload FROM corpora WHERE corpus_id = ?", (corpus_id,)
    ).fetchone()
    conn.close()
    if not row:
        return None
    return CorpusState.model_validate_json(row[0])


def latest_corpus() -> CorpusState | None:
    init_db()
    conn = sqlite3.connect(_db_path())
    row = conn.execute(
        "SELECT payload FROM corpora ORDER BY created_at DESC LIMIT 1"
    ).fetchone()
    conn.close()
    if not row:
        return None
    return CorpusState.model_validate_json(row[0])


def save_run(result: ExtractionResult, corpus_id: str | None = None) -> ExtractionResult:
    init_db()
    if not result.run_id:
        result.run_id = str(uuid.uuid4())
    path = get_settings().data_dir / "runs" / f"{result.run_id}.json"
    path.write_text(result.model_dump_json(indent=2), encoding="utf-8")
    try:  # the JSON file above already holds the result; the index is a convenience
        conn = sqlite3.connect(_db_path())
        conn.execute(
            "INSERT OR REPLACE INTO runs(run_id, corpus_id, payload, created_at) VALUES (?, ?, ?, ?)",
            (
                result.run_id,
                corpus_id,
                result.model_dump_json(),
                datetime.now(timezone.utc).isoformat(),
            ),
        )
        conn.commit()
        conn.close()
    except sqlite3.Error:
        logging.getLogger(__name__).exception("could not index run %s", result.run_id)
    return result


def get_run(run_id: str) -> ExtractionResult | None:
    path = get_settings().data_dir / "runs" / f"{run_id}.json"
    if path.exists():
        return ExtractionResult.model_validate_json(path.read_text(encoding="utf-8"))
    init_db()
    conn = sqlite3.connect(_db_path())
    row = conn.execute("SELECT payload FROM runs WHERE run_id = ?", (run_id,)).fetchone()
    conn.close()
    if not row:
        return None
    return ExtractionResult.model_validate_json(row[0])


def _demo_file(name: str, demo_id: str | None) -> Path | None:
    """A demo's file; with no id, demo 1's (or the first demo that has it, for comparison.json)."""
    from app.services import demo

    try:
        ids = [demo.resolve_id(demo_id)] if demo_id else demo.demo_ids()
    except FileNotFoundError:
        return None
    for did in ids:
        path = demo.demo_dir(did) / name
        if path.exists():
            return path
        if name == "results.json":
            return None
    return None


def demo_of_corpus(source: str | None) -> str | None:
    """'demo:k2p' / 'demo_full:k2p' -> 'k2p'; plain 'demo' -> None (demo 1)."""
    s = str(source or "")
    return s.split(":", 1)[1] if s.startswith("demo") and ":" in s else None


def load_demo_results(demo_id: str | None = None) -> ExtractionResult | None:
    path = _demo_file("results.json", demo_id)
    if path is None:
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    result = ExtractionResult.model_validate(data)
    result.cached = True
    if not result.cached_label:
        result.cached_label = "Cached Savant demo run (offline)"
    return result


def load_demo_comparison(demo_id: str | None = None) -> dict[str, Any] | None:
    path = _demo_file("comparison.json", demo_id)
    if path is None:
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def new_id(prefix: str = "") -> str:
    return f"{prefix}{uuid.uuid4().hex[:12]}"
