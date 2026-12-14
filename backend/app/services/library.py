"""Run library: every finished mapping is saved to a folder the user chooses, so it can be reopened
later without asking Savant again, extended with more PDFs, and asked new questions.

Layout (root is set by the user; default data/library):

    <root>/<folder>/<run_id>/
        meta.json     summary for the History list: protein, date, papers, tokens, cost, parent
        result.json   the ExtractionResult (findings, properties, reconciliation)
        corpus.txt    the exact text Savant read
        texts/        per-paper text (lets "add PDFs" merge without re-parsing)
        pdfs/         the PDFs themselves (evidence links and page lookups keep working)
        asks.jsonl    every question asked about this run, with its answer and usage

`folder` is a plain subfolder name ("collections" in the UI). Nothing is kept in a database: the
folders are the history, so they can be copied, backed up or opened on another machine.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.models.schema import CorpusPaper, CorpusState, ExtractionResult
from app.services import store, usage
from app.services.pdf_parser import estimate_tokens

DEFAULT_FOLDER = "General"
_LOCK = threading.Lock()
_WIN = re.compile(r"^([A-Za-z]):[\\/](.*)$")


# ------------------------------------------------------------------ settings / paths


def _settings_file() -> Path:
    return get_settings().data_dir / "library.json"


def to_local_path(raw: str) -> Path:
    """Accept 'D:\\runs\\bodyprot' when the backend runs in WSL/Linux (-> /mnt/d/runs/bodyprot)."""
    raw = raw.strip().strip('"')
    m = _WIN.match(raw)
    if m and os.name != "nt":
        rest = m.group(2).replace("\\", "/")
        return Path(f"/mnt/{m.group(1).lower()}/{rest}")
    return Path(raw).expanduser()


def to_display(path: str) -> str:
    """/mnt/d/runs -> D:\\runs, so a Windows user sees a path they recognise."""
    m = re.match(r"^/mnt/([a-z])/(.*)$", path)
    return f"{m.group(1).upper()}:\\" + m.group(2).replace("/", "\\") if m else path


def config() -> dict[str, Any]:
    default = to_display(str(get_settings().data_dir / "library"))
    try:
        cfg = json.loads(_settings_file().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        cfg = {}
    shown = cfg.get("root") or default
    return {"root": shown, "resolved": str(to_local_path(shown)), "default": default}


def set_root(raw: str) -> dict[str, Any]:
    if not raw.strip():
        raise ValueError("Give a folder path.")
    path = to_local_path(raw)
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".bodyprot_write_test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        raise ValueError(f"Cannot write to {raw}: {exc}") from exc
    _settings_file().write_text(json.dumps({"root": raw.strip()}), encoding="utf-8")
    return config()


def root() -> Path:
    p = to_local_path(config()["root"])
    p.mkdir(parents=True, exist_ok=True)
    return p


def _clean_folder(name: str | None) -> str:
    name = (name or "").strip() or DEFAULT_FOLDER
    name = re.sub(r"[^\w\-. ()+&]", "_", name).strip(" .")
    return name[:80] or DEFAULT_FOLDER


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "run"


def _run_dir(run_id: str) -> Path:
    if not re.fullmatch(r"[\w\-]+", run_id):
        raise FileNotFoundError(run_id)
    hits = list(root().glob(f"*/{run_id}/meta.json"))
    if not hits:
        raise FileNotFoundError(run_id)
    return hits[0].parent


# ------------------------------------------------------------------ listing


def folders() -> list[dict[str, Any]]:
    out = []
    for d in sorted(p for p in root().iterdir() if p.is_dir() and not p.name.startswith(".")):
        out.append({"name": d.name, "runs": sum(1 for _ in d.glob("*/meta.json"))})
    if not any(f["name"] == DEFAULT_FOLDER for f in out):
        out.insert(0, {"name": DEFAULT_FOLDER, "runs": 0})
    return out


def create_folder(name: str) -> dict[str, Any]:
    (root() / _clean_folder(name)).mkdir(parents=True, exist_ok=True)
    return {"folders": folders()}


def _read_meta(path: Path) -> dict[str, Any] | None:
    try:
        meta = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    meta["folder"] = path.parent.parent.name
    meta["asks"] = _ask_totals(path.parent)
    meta["total_cost_usd"] = round((meta.get("usage") or {}).get("cost_usd", 0) + meta["asks"]["cost_usd"], 6)
    return meta


def runs(folder: str | None = None) -> list[dict[str, Any]]:
    pattern = f"{_clean_folder(folder)}/*/meta.json" if folder else "*/*/meta.json"
    metas = [m for m in (_read_meta(p) for p in root().glob(pattern)) if m]
    return sorted(metas, key=lambda m: m.get("created", 0), reverse=True)


# ------------------------------------------------------------------ saving


def _paper_files(corpus: CorpusState) -> list[tuple[CorpusPaper, Path | None, Path | None]]:
    """(paper, pdf path, per-paper text path) for every paper of a corpus, wherever it came from."""
    base = Path(corpus.text_path).parent
    out = []
    for p in corpus.papers:
        pdf = Path(p.path) if p.path and Path(p.path).exists() else None
        stem = Path(p.path).stem if p.path else ""
        txt = None
        for cand in (base / "texts" / f"{stem}.txt", (pdf.parent.parent / "texts" / f"{stem}.txt") if pdf else None):
            if cand and cand.exists():
                txt = cand
                break
        out.append((p, pdf, txt))
    return out


def save_run(
    result: ExtractionResult,
    corpus: CorpusState,
    *,
    folder: str | None,
    usage_rows: list[dict[str, Any]],
    seconds: float,
    parent: str | None = None,
    copy_pdfs: bool = False,
) -> dict[str, Any]:
    """Save a run. The paper texts are always kept (Ask and re-runs need them); the PDFs only when
    copy_pdfs, otherwise the run points at the PDFs where they already are."""
    folder = _clean_folder(folder)
    run_id = f"{time.strftime('%Y%m%d-%H%M%S')}_{_slug(result.protein_group)}"
    dest = root() / folder / run_id
    n = 2
    while dest.exists():
        dest = root() / folder / f"{run_id}-{n}"
        n += 1
    run_id = dest.name
    (dest / "texts").mkdir(parents=True)
    if copy_pdfs:
        (dest / "pdfs").mkdir()

    papers: list[CorpusPaper] = []
    for p, pdf, txt in _paper_files(corpus):
        q = p.model_copy()
        if pdf:
            if copy_pdfs:
                target = dest / "pdfs" / pdf.name
                if not target.exists():
                    shutil.copy2(pdf, target)
                q.path = str(target)
            if txt:
                shutil.copy2(txt, dest / "texts" / f"{pdf.stem}.txt")
        papers.append(q)
    shutil.copy2(corpus.text_path, dest / "corpus.txt")

    result = result.model_copy(deep=True)
    result.run_id = run_id
    (dest / "result.json").write_text(result.model_dump_json(indent=2), encoding="utf-8")

    keys = ("prompt_tokens", "cached_tokens", "completion_tokens", "reasoning_tokens", "total_tokens")
    used: dict[str, Any] = {k: sum(r.get(k, 0) for r in usage_rows) for k in keys}
    used["cost_usd"] = round(sum(usage.cost(r["prompt_tokens"], r["cached_tokens"], r["completion_tokens"]) for r in usage_rows), 6)
    used["requests"] = len(usage_rows)
    meta = {
        "run_id": run_id,
        "protein_group": result.protein_group,
        "created": time.time(),
        "model": result.model,
        "paper_count": len(papers),
        "token_count": corpus.token_count,
        "findings": len(result.findings),
        "seconds": round(seconds, 1),
        "usage": used,
        "parent": parent,
        "pdfs_copied": copy_pdfs,
        "page_count": sum(p.page_count for p in papers),
        "papers": [{"doi": p.doi, "title": p.title, "file": Path(p.path).name if p.path else "", "tokens": p.tokens,
                    "pages": p.page_count, "path": p.path} for p in papers],
    }
    (dest / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    meta["folder"] = folder
    return meta


# ------------------------------------------------------------------ reopening


def corpus_id_for(run_id: str) -> str:
    return f"lib_{run_id}"


def open_run(run_id: str) -> dict[str, Any]:
    """Register the run's corpus and return it with the saved result. No Savant call."""
    d = _run_dir(run_id)
    meta = _read_meta(d / "meta.json") or {}
    result = ExtractionResult.model_validate_json((d / "result.json").read_text(encoding="utf-8"))
    result.cached = True
    result.cached_label = f"Saved run · {time.strftime('%Y-%m-%d %H:%M', time.localtime(meta.get('created', 0)))}"
    result.run_id = run_id
    papers = []
    for p in meta.get("papers", []):
        pdf = _pdf_of(d, p)
        papers.append(
            CorpusPaper(doi=p.get("doi", ""), title=p.get("title", ""), path=str(pdf) if pdf else "",
                        tokens=p.get("tokens", 0), page_count=p.get("pages", 0))
        )
    state = CorpusState(
        corpus_id=corpus_id_for(run_id),
        papers=papers,
        token_count=meta.get("token_count", 0),
        text_path=str(d / "corpus.txt"),
        source="library",
    )
    store.save_corpus(state)
    return {"meta": meta, "result": result.model_dump(mode="json"), "corpus": state.model_dump(), "asks": asks(run_id)}


def _pdf_of(d: Path, p: dict[str, Any]) -> Path | None:
    """The run's own copy of a paper's PDF, else the PDF where it was when the run was saved."""
    for cand in (d / "pdfs" / p["file"] if p.get("file") else None, Path(p["path"]) if p.get("path") else None):
        if cand and cand.exists():
            return cand
    return None


def base_texts(run_id: str) -> list[tuple[CorpusPaper, str]]:
    """Papers and texts of a saved run, to merge with newly uploaded PDFs (no re-parsing)."""
    d = _run_dir(run_id)
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    out = []
    for p in meta.get("papers", []):
        stem = Path(p.get("file") or "").stem
        tfile = d / "texts" / f"{stem}.txt"
        if not stem or not tfile.exists():
            continue
        text = tfile.read_text(encoding="utf-8")
        pdf = _pdf_of(d, p) or d / "pdfs" / p["file"]
        out.append(
            (
                CorpusPaper(doi=p.get("doi", ""), title=p.get("title", ""), path=str(pdf), tokens=p.get("tokens") or estimate_tokens(text)),
                text,
            )
        )
    return out


# ------------------------------------------------------------------ asks, moves, deletes


def _ask_totals(d: Path) -> dict[str, Any]:
    n, cost = 0, 0.0
    f = d / "asks.jsonl"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                u = json.loads(line).get("usage") or {}
            except json.JSONDecodeError:
                continue
            n += 1
            cost += usage.cost(u.get("prompt_tokens", 0), u.get("cached_tokens", 0), u.get("completion_tokens", 0))
    return {"count": n, "cost_usd": round(cost, 6)}


def add_ask(run_id: str, question: str, answer: str, used: dict[str, Any] | None) -> None:
    try:
        d = _run_dir(run_id)
    except FileNotFoundError:
        return
    row = {"ts": time.time(), "question": question, "answer": answer, "usage": used}
    with _LOCK, (d / "asks.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")


def asks(run_id: str) -> list[dict[str, Any]]:
    f = _run_dir(run_id) / "asks.jsonl"
    if not f.exists():
        return []
    out = []
    for line in f.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return out


def move_run(run_id: str, folder: str) -> dict[str, Any]:
    src = _run_dir(run_id)
    dest = root() / _clean_folder(folder) / run_id
    if dest != src:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dest))
    return _read_meta(dest / "meta.json") or {}


def delete_run(run_id: str) -> None:
    """Moves the run to <root>/.trash (recoverable by hand), not a hard delete."""
    src = _run_dir(run_id)
    trash = root() / ".trash"
    trash.mkdir(exist_ok=True)
    shutil.move(str(src), str(trash / f"{src.parent.name}__{run_id}"))
