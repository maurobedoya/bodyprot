"""Upload jobs for the user's own PDFs: many files (or a whole folder) in batches, parsed in the
background with progress, so 1000 PDFs neither hit the multipart file limit nor block the server.

Flow:  create() -> add_files() (repeat, a few dozen per request) -> start_parse() -> poll get()
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.models.schema import CorpusPaper, CorpusState
from app.services import store
from app.services.pdf_parser import estimate_tokens, parse_pdf

logger = logging.getLogger(__name__)

BREAK = "\n\n===== PAPER BREAK =====\n\n"
WINDOW_TOKENS = 4_000_000
SAFE_TOKENS = 3_800_000  # leave room for the prompt and the answer
WORKERS = 4

_JOBS: dict[str, dict[str, Any]] = {}
_LOCK = threading.Lock()


def _dir(upload_id: str) -> Path:
    return get_settings().data_dir / "uploads" / upload_id


def _set(upload_id: str, **kw: Any) -> None:
    with _LOCK:
        _JOBS[upload_id].update(kw)


def get(upload_id: str) -> dict[str, Any] | None:
    with _LOCK:
        job = _JOBS.get(upload_id)
        if not job:
            return None
        out = dict(job)
    out["elapsed"] = round(time.time() - out["started"], 1)
    return out


def create(protein_group: str = "", base_run: str | None = None) -> dict[str, Any]:
    """`base_run`: a saved library run whose papers are merged in (their text is reused, not re-parsed)."""
    upload_id = store.new_id("corpus_")
    _dir(upload_id).mkdir(parents=True, exist_ok=True)
    with _LOCK:
        _JOBS[upload_id] = {
            "upload_id": upload_id,
            "phase": "receiving",
            "received": 0,
            "done": 0,
            "total": 0,
            "failed": [],
            "current": None,
            "corpus": None,
            "error": None,
            "started": time.time(),
            "protein_group": protein_group,
            "window_tokens": WINDOW_TOKENS,
            "base_run": base_run,
            "base_papers": 0,
            "cancelled": False,
        }
    return get(upload_id)  # type: ignore[return-value]


def _safe_name(name: str) -> str:
    # folder uploads send "sub/dir/file.pdf": keep the file name, make it filesystem-safe
    base = Path(name.replace("\\", "/")).name
    return re.sub(r"[^\w.\-()+ ]", "_", base) or "paper.pdf"


def add_file(upload_id: str, filename: str, fileobj) -> str | None:
    """Save one uploaded PDF. Returns the stored name, or None if it is not a PDF."""
    if not filename.lower().endswith(".pdf") or _cancelled(upload_id):
        return None
    pdf_dir = _dir(upload_id) / "pdfs"
    pdf_dir.mkdir(parents=True, exist_ok=True)
    name = _safe_name(filename)
    dest = pdf_dir / name
    n = 2
    while dest.exists():  # same file name in two subfolders
        dest = pdf_dir / f"{Path(name).stem}__{n}.pdf"
        n += 1
    with dest.open("wb") as f:
        while chunk := fileobj.read(1 << 20):
            f.write(chunk)
    with _LOCK:
        _JOBS[upload_id]["received"] += 1
    return dest.name


_DOI_STEM = re.compile(r"^(10\.\d{4,9})_(.+?)(__\d+)?$")


def _doi_from_name(stem: str) -> str:
    """'10.1002_adma.202103471' (a DOI saved as a file name) -> '10.1002/adma.202103471'."""
    m = _DOI_STEM.match(stem)
    return f"{m.group(1)}/{m.group(2)}" if m else stem


def _parse_one(path: Path, text_dir: Path) -> tuple[CorpusPaper, str]:
    parsed = parse_pdf(path, doi=_doi_from_name(path.stem), title=path.stem)
    parsed.paper.tokens = estimate_tokens(parsed.text)
    (text_dir / f"{path.stem}.txt").write_text(parsed.text, encoding="utf-8")
    return parsed.paper, parsed.text


class _Cancelled(Exception):
    pass


def cancel(upload_id: str) -> dict[str, Any] | None:
    """Stop receiving/parsing; the uploaded files are deleted."""
    with _LOCK:
        job = _JOBS.get(upload_id)
        if not job:
            return None
        job["cancelled"] = True
        if job["phase"] not in ("done", "error"):
            job["phase"] = "cancelled"
    if job["phase"] == "cancelled":
        threading.Thread(target=_remove_later, args=(upload_id,), daemon=True).start()
    return get(upload_id)


def _remove_later(upload_id: str) -> None:
    import shutil

    time.sleep(3)  # let a running parse step notice and stop first
    shutil.rmtree(_dir(upload_id), ignore_errors=True)


def _cancelled(upload_id: str) -> bool:
    with _LOCK:
        return bool(_JOBS.get(upload_id, {}).get("cancelled"))


def _run_parse(upload_id: str) -> None:
    root = _dir(upload_id)
    pdfs = sorted((root / "pdfs").glob("*.pdf"))
    with _LOCK:
        base_run = _JOBS[upload_id].get("base_run")
    text_dir = root / "texts"
    text_dir.mkdir(exist_ok=True)
    _set(upload_id, phase="parsing", total=len(pdfs), done=0, parse_started=time.time())
    results: dict[int, tuple[CorpusPaper, str]] = {}
    failed: list[dict[str, str]] = []
    try:
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            futures = {pool.submit(_parse_one, p, text_dir): (i, p) for i, p in enumerate(pdfs)}
            for fut in futures:
                i, p = futures[fut]
                if _cancelled(upload_id):
                    for f in futures:
                        f.cancel()
                    raise _Cancelled()
                try:
                    results[i] = fut.result()
                except Exception as exc:  # broken / encrypted PDF: skip it, keep going
                    logger.warning("skip %s: %s", p.name, exc)
                    failed.append({"file": p.name, "error": str(exc)[:200] or exc.__class__.__name__})
                with _LOCK:
                    job = _JOBS[upload_id]
                    job["done"] += 1
                    job["current"] = p.name
                    job["failed"] = list(failed)
        ordered = [results[i] for i in sorted(results)]
        if base_run:
            from app.services import library

            base = library.base_texts(base_run)
            for bp, bt in base:  # keep every text next to the corpus (fit_to_window reads them)
                tf = text_dir / f"{Path(bp.path).stem}.txt"
                if not tf.exists():
                    tf.write_text(bt, encoding="utf-8")
            seen = {Path(p.path).name for p, _ in base} | {p.doi for p, _ in base if p.doi}
            # papers already in the saved run are not added twice (same file name or DOI)
            ordered = base + [(p, t) for p, t in ordered if Path(p.path).name not in seen and (not p.doi or p.doi not in seen)]
            _set(upload_id, base_papers=len(base))
        if not ordered:
            raise RuntimeError("None of the PDFs could be read.")
        _set(upload_id, phase="indexing", current=None)
        papers = [p for p, _ in ordered]
        corpus_text = BREAK.join(t for _, t in ordered)
        text_path = root / "corpus.txt"
        text_path.write_text(corpus_text, encoding="utf-8")
        state = CorpusState(
            corpus_id=upload_id,
            papers=papers,
            token_count=sum(p.tokens for p in papers),
            text_path=str(text_path),
            source="upload",
        )
        store.save_corpus(state)
        _set(upload_id, phase="done", corpus=state.model_dump())
    except _Cancelled:
        _set(upload_id, phase="cancelled")
    except Exception as exc:
        logger.exception("upload parse failed")
        _set(upload_id, phase="error", error=str(exc))


def start_parse(upload_id: str) -> dict[str, Any] | None:
    with _LOCK:
        job = _JOBS.get(upload_id)
        if not job:
            return None
        if job["phase"] in ("parsing", "indexing", "done"):
            return dict(job)
        job["phase"] = "parsing"
    threading.Thread(target=_run_parse, args=(upload_id,), daemon=True).start()
    return get(upload_id)


def fit_to_window(corpus_id: str, max_tokens: int = SAFE_TOKENS) -> CorpusState:
    """New corpus with the first papers (upload order) that fit one Savant request."""
    src = store.get_corpus(corpus_id)
    if not src:
        raise FileNotFoundError(corpus_id)
    root = Path(src.text_path).parent
    text_dir = root / "texts"
    keep: list[CorpusPaper] = []
    texts: list[str] = []
    total = 0
    for p in src.papers:
        stem = Path(p.path).stem
        tfile = text_dir / f"{stem}.txt"
        if not tfile.exists():
            continue
        tok = p.tokens or estimate_tokens(tfile.read_text(encoding="utf-8"))
        if total + tok > max_tokens:
            continue
        total += tok
        keep.append(p)
        texts.append(tfile.read_text(encoding="utf-8"))
    if not keep:
        raise ValueError("No paper fits the token budget.")
    new_id = f"{corpus_id}_fit{len(keep)}"
    text_path = root / f"corpus_fit{len(keep)}.txt"
    text_path.write_text(BREAK.join(texts), encoding="utf-8")
    state = CorpusState(corpus_id=new_id, papers=keep, token_count=total, text_path=str(text_path), source="upload")
    (root / f"fit{len(keep)}.json").write_text(json.dumps({"from": corpus_id, "papers": len(keep), "tokens": total}), encoding="utf-8")
    return store.save_corpus(state)
