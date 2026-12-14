"""Demo corpora: manifest (in git) -> PDFs (downloaded on demand) -> parsed cache.

There can be several demos, one folder each under demo/ (demo 1 first, by the manifest's
"order"). Layout of one demo (everything except the small JSON/MD files is gitignored):

    demo/<id>/manifest.json        paper list, PMC OA pdf_url, license, default flag
    demo/<id>/corpus_dois.txt      plain DOI list
    demo/<id>/results.json         cached live Savant run on the default subset
    demo/<id>/comparison.json      long context vs RAG metrics for that run (optional)
    demo/<id>/pdfs/                downloaded PDFs           (gitignored)
    demo/<id>/cache/papers/*.txt   per-paper parsed text      (gitignored)
    demo/<id>/cache/corpus.txt     default subset corpus      (gitignored)
    demo/<id>/cache/full/...       full set corpus            (gitignored)

An older single-demo folder (demo/manifest.json at the top, e.g. DEMO_DIR pointing at one
test set) still works: it is the only demo, with id "default".
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Literal

import httpx

from app.config import get_settings
from app.models.schema import CorpusPaper
from app.services.pdf_parser import estimate_tokens, parse_pdf

logger = logging.getLogger(__name__)

Subset = Literal["default", "full"]
BREAK = "\n\n===== PAPER BREAK =====\n\n"
USER_AGENT = "BodyProt/0.1 (open-access demo corpus downloader)"
WORKERS = 4


# ------------------------------------------------------------------ demos

LEGACY = "default"


def root_dir() -> Path:
    return get_settings().demo_dir


_MANIFESTS: dict[Path, tuple[float, dict[str, Any]]] = {}


def _read_manifest(path: Path) -> dict[str, Any]:
    """Parsed manifest, cached until the file changes (they are a few hundred KB)."""
    mtime = path.stat().st_mtime
    hit = _MANIFESTS.get(path)
    if hit and hit[0] == mtime:
        return hit[1]
    data = json.loads(path.read_text(encoding="utf-8"))
    _MANIFESTS[path] = (mtime, data)
    return data


def demo_ids() -> list[str]:
    """Demo folders in display order (demo 1 first)."""
    root = root_dir()
    found: list[tuple[int, str]] = []
    if root.is_dir():
        for d in root.iterdir():
            m = d / "manifest.json"
            if d.is_dir() and m.exists():
                try:
                    order = int(_read_manifest(m).get("order") or 99)
                except Exception:
                    order = 99
                found.append((order, d.name))
    if found:
        return [name for _, name in sorted(found)]
    return [LEGACY] if (root / "manifest.json").exists() else []


def resolve_id(demo_id: str | None) -> str:
    ids = demo_ids()
    if demo_id and demo_id in ids:
        return demo_id
    if demo_id and demo_id != LEGACY:
        raise FileNotFoundError(f"unknown demo {demo_id!r}")
    return ids[0] if ids else LEGACY


# ------------------------------------------------------------------ paths

def demo_dir(demo_id: str | None = None) -> Path:
    did = resolve_id(demo_id)
    return root_dir() if did == LEGACY else root_dir() / did


def pdf_dir(demo_id: str | None = None) -> Path:
    return demo_dir(demo_id) / "pdfs"


def cache_dir(subset: Subset = "default", demo_id: str | None = None) -> Path:
    base = demo_dir(demo_id) / "cache"
    return base if subset == "default" else base / "full"


def papers_cache_dir(demo_id: str | None = None) -> Path:
    return demo_dir(demo_id) / "cache" / "papers"


# --------------------------------------------------------------- manifest

def load_manifest(demo_id: str | None = None) -> dict[str, Any]:
    path = demo_dir(demo_id) / "manifest.json"
    if not path.exists():
        raise FileNotFoundError(f"{path} not found")
    return _read_manifest(path)


def subset_papers(manifest: dict[str, Any], subset: Subset) -> list[dict[str, Any]]:
    papers = manifest["papers"]
    return [p for p in papers if p.get("default")] if subset == "default" else list(papers)


def _pdf_ok(path: Path) -> bool:
    try:
        if path.stat().st_size < 1024:
            return False
        with path.open("rb") as f:
            return f.read(5) == b"%PDF-"
    except OSError:
        return False


def _present(paper: dict[str, Any], demo_id: str | None = None) -> bool:
    return _pdf_ok(pdf_dir(demo_id) / paper["file"])


# ------------------------------------------------------------------- job

class _Job:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.thread: threading.Thread | None = None
        self.state: dict[str, Any] = {"running": False, "phase": "idle"}

    def update(self, **kw: Any) -> None:
        with self.lock:
            self.state.update(kw)

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            return dict(self.state)


JOBS: dict[str, _Job] = {}
_JOBS_LOCK = threading.Lock()


def job_of(demo_id: str) -> _Job:
    with _JOBS_LOCK:
        return JOBS.setdefault(demo_id, _Job())


def _results_summary(demo_id: str) -> dict[str, Any] | None:
    path = demo_dir(demo_id) / "results.json"
    if not path.exists():
        return None
    try:
        r = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    findings = r.get("findings") or []
    return {"findings": len(findings), "papers": r.get("paper_count"),
            "verified": sum(1 for f in findings if f.get("quote_verified")),
            "proteins": len({(f.get("protein") or {}).get("name") for f in findings}),
            "tokens": r.get("token_count"), "label": r.get("cached_label"),
            "protein_group": r.get("protein_group")}


def _on_disk(demo_id: str) -> dict[str, int]:
    """File name -> size of the demo's PDFs, from one directory listing (cheap on slow mounts).
    Downloads are checked with _pdf_ok before they get their final name."""
    try:
        with os.scandir(pdf_dir(demo_id)) as it:
            return {e.name: e.stat().st_size for e in it if e.is_file()}
    except OSError:
        return {}


def status(demo_id: str | None = None) -> dict[str, Any]:
    try:
        did = resolve_id(demo_id)
        manifest = load_manifest(did)
    except FileNotFoundError:
        return {"available": False, "job": job_of(demo_id or LEGACY).snapshot()}
    out: dict[str, Any] = {
        "available": True,
        "id": did,
        "name": manifest.get("name"),
        "short": manifest.get("short") or manifest.get("name"),
        "protein_group": manifest.get("protein_group"),
        "description": manifest.get("description"),
        "context_window_tokens": manifest.get("context_window_tokens", 4_000_000),
        "has_results": (demo_dir(did) / "results.json").exists(),
        "results": _results_summary(did),
        "job": job_of(did).snapshot(),
        "subsets": {},
    }
    ids = demo_ids()
    out["number"] = ids.index(did) + 1 if did in ids else 1
    disk = _on_disk(did)
    for subset in ("default", "full"):
        papers = subset_papers(manifest, subset)  # type: ignore[arg-type]
        present = sum(1 for p in papers if disk.get(p["file"], 0) >= 1024)
        out["subsets"][subset] = {
            "papers": len(papers),
            "downloaded": present,
            "ready": present == len(papers),
            "parsed": (cache_dir(subset, did) / "corpus_meta.json").exists(),  # type: ignore[arg-type]
            "tokens_est": sum(p.get("tokens_est") or 0 for p in papers),
            "pages": sum(p.get("pages") or 0 for p in papers),
        }
    return out


def list_status() -> dict[str, Any]:
    """Every demo, demo 1 first."""
    return {"demos": [status(d) for d in demo_ids()]}


def _download_one(client: httpx.Client, paper: dict[str, Any], demo_id: str) -> str | None:
    """Return None on success, else an error message."""
    dest = pdf_dir(demo_id) / paper["file"]
    if _pdf_ok(dest):
        return None
    url = paper.get("pdf_url")
    if not url:
        return "no pdf_url"
    tmp = dest.with_suffix(".part")
    delay = 2.0
    last = ""
    for _ in range(3):
        try:
            with client.stream("GET", url) as r:
                if r.status_code != 200:
                    last = f"HTTP {r.status_code}"
                    if r.status_code in (404, 403):
                        break
                    raise httpx.HTTPError(last)
                with tmp.open("wb") as f:
                    for chunk in r.iter_bytes(65536):
                        f.write(chunk)
            if not _pdf_ok(tmp):
                last = "not a PDF"
                tmp.unlink(missing_ok=True)
                break
            tmp.replace(dest)
            return None
        except (httpx.HTTPError, OSError) as exc:
            last = last or str(exc) or exc.__class__.__name__
            time.sleep(delay)
            delay *= 2
    tmp.unlink(missing_ok=True)
    return last or "download failed"


def _parse_paper(paper: dict[str, Any], demo_id: str) -> tuple[CorpusPaper, str]:
    pid = paper.get("id") or paper.get("doi") or paper.get("pmcid")
    txt = papers_cache_dir(demo_id) / (pid.replace("/", "_") + ".txt")
    meta_path = txt.with_suffix(".json")
    if txt.exists() and meta_path.exists():
        return CorpusPaper.model_validate_json(meta_path.read_text(encoding="utf-8")), txt.read_text(encoding="utf-8")
    pdf = pdf_dir(demo_id) / paper["file"]
    parsed = parse_pdf(
        pdf,
        doi=pid,
        title=paper.get("title") or "",
        year=paper.get("year"),
        license_name=paper.get("license") or "",
    )
    parsed.paper.path = str(pdf.resolve())
    txt.parent.mkdir(parents=True, exist_ok=True)
    txt.write_text(parsed.text, encoding="utf-8")
    meta_path.write_text(parsed.paper.model_dump_json(), encoding="utf-8")
    return parsed.paper, parsed.text


def build_cache(subset: Subset = "default", progress=None, demo_id: str | None = None) -> dict[str, Any]:
    """Parse the subset's PDFs into cache/<subset>/corpus.txt (+ meta). Returns meta."""
    did = resolve_id(demo_id)
    manifest = load_manifest(did)
    papers = [p for p in subset_papers(manifest, subset) if _present(p, did)]
    if not papers:
        raise FileNotFoundError("demo PDFs not downloaded")
    out_papers: list[dict[str, Any]] = []
    texts: list[str] = []
    for i, p in enumerate(papers, start=1):
        try:
            paper, text = _parse_paper(p, did)
        except Exception as exc:  # broken PDF: skip, keep going
            logger.warning("skip %s: %s", p.get("file"), exc)
            continue
        out_papers.append(paper.model_dump())
        texts.append(text)
        if progress:
            progress(i, len(papers))
    corpus_text = BREAK.join(texts)
    target = cache_dir(subset, did)
    target.mkdir(parents=True, exist_ok=True)
    (target / "corpus.txt").write_text(corpus_text, encoding="utf-8")
    meta = {
        "corpus_id": f"demo_{did}_{subset}_{len(out_papers)}",
        "demo": did,
        "subset": subset,
        "papers": out_papers,
        "token_count": estimate_tokens(corpus_text),
    }
    (target / "corpus_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


def _run_job(subset: Subset, did: str) -> None:
    JOB = job_of(did)
    try:
        manifest = load_manifest(did)
        papers = subset_papers(manifest, subset)
        pdf_dir(did).mkdir(parents=True, exist_ok=True)
        todo = [p for p in papers if not _present(p, did)]
        done = len(papers) - len(todo)
        failed: list[dict[str, str]] = []
        JOB.update(phase="download", done=done, total=len(papers), failed=[], current=None)
        headers = {"User-Agent": USER_AGENT}
        with httpx.Client(headers=headers, timeout=120.0, follow_redirects=True) as client:
            with ThreadPoolExecutor(max_workers=WORKERS) as pool:
                futures = {pool.submit(_download_one, client, p, did): p for p in todo}
                for fut in as_completed(futures):
                    p = futures[fut]
                    err = fut.result()
                    done += 1
                    if err:
                        failed.append({"id": p.get("id") or p.get("doi"), "title": p.get("title") or "", "error": err})
                    JOB.update(done=done, failed=list(failed), current=p.get("title"))
        JOB.update(phase="parse", done=0, total=len(papers) - len(failed), current=None)
        meta = build_cache(subset, progress=lambda i, n: JOB.update(done=i, total=n), demo_id=did)
        JOB.update(
            running=False,
            phase="done",
            papers=len(meta["papers"]),
            token_count=meta["token_count"],
            finished_at=time.time(),
        )
    except Exception as exc:  # surface to UI
        logger.exception("demo download failed")
        JOB.update(running=False, phase="error", error=str(exc))


def start_download(subset: Subset = "default", demo_id: str | None = None) -> dict[str, Any]:
    did = resolve_id(demo_id)
    JOB = job_of(did)
    with JOB.lock:
        if JOB.state.get("running"):
            return dict(JOB.state)
        JOB.state = {"running": True, "phase": "starting", "subset": subset, "done": 0, "total": 0, "failed": []}
        JOB.thread = threading.Thread(target=_run_job, args=(subset, did), daemon=True)
        JOB.thread.start()
        return dict(JOB.state)
