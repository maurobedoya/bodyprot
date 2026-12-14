from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.config import get_settings
from app.models.schema import ExtractionResult
from app.services.extract import run_extraction
from app.services.subq import SubQClient
from app.services import batching, library, store, usage
from app.services.subq import Cancelled

router = APIRouter(prefix="/extract", tags=["extract"])


class ExtractRequest(BaseModel):
    corpus_id: str | None = None
    protein_group: str = "K2P channels"
    use_cache: bool = True
    force_live: bool = False
    # Open the demo's analyzed map straight from demo/results.json: no PDFs, no corpus, no key.
    demo_cached: bool = False
    demo: str | None = None  # which demo's cached map (demo 1 when empty)


def _serve_cached(protein_group: str, corpus_id: str | None = None, demo_id: str | None = None) -> ExtractionResult | None:
    cached = store.load_demo_results(demo_id)
    if not cached:
        return None
    cached.protein_group = cached.protein_group or protein_group
    cached.cached = True
    if not cached.cached_label:
        cached.cached_label = "Cached Savant demo run"
    return store.save_run(cached, corpus_id)


@router.post("")
async def extract(req: ExtractRequest) -> ExtractionResult:
    settings = get_settings()
    if req.demo_cached:
        cached = _serve_cached(req.protein_group, demo_id=req.demo)
        if cached:
            return cached
        raise HTTPException(404, "demo/results.json not found")
    corpus = store.get_corpus(req.corpus_id) if req.corpus_id else store.latest_corpus()
    is_demo = bool(corpus and str(corpus.source).startswith("demo"))
    demo_id = store.demo_of_corpus(corpus.source) if corpus else None

    # Default: instant cached results for demo / when cache requested.
    if not req.force_live and req.use_cache:
        if is_demo or corpus is None:
            cached = _serve_cached(req.protein_group, corpus.corpus_id if corpus else None, demo_id)
            if cached:
                return cached

    if not corpus:
        cached = _serve_cached(req.protein_group)
        if cached:
            return cached
        raise HTTPException(404, "No corpus loaded. Upload PDFs or load the demo corpus.")

    client = SubQClient(settings)
    if not client.available:
        cached = _serve_cached(req.protein_group, corpus.corpus_id, demo_id) if is_demo else None
        if cached:
            cached.cached_label = "Cached Savant run — no SubQ API key set"
            return cached
        raise HTTPException(
            503,
            "No SubQ API key (add yours in Settings) and no cached demo results are available.",
        )

    # Run blocking Savant I/O off the event loop so /api/health stays responsive.
    def _run() -> ExtractionResult:
        text = Path(corpus.text_path).read_text(encoding="utf-8")
        return run_extraction(
            text,
            req.protein_group,
            paper_count=len(corpus.papers),
            token_count=corpus.token_count,
            mode="full_corpus",
            client=client,
        )

    result = await asyncio.to_thread(_run)
    return store.save_run(result, corpus.corpus_id)


@router.get("/demo")
async def demo_results(id: str | None = None) -> ExtractionResult:
    cached = _serve_cached("", demo_id=id)
    if not cached:
        raise HTTPException(404, "demo/results.json not found")
    return cached


# ---- live extraction as a background job, with elapsed time and streaming progress ----

import threading  # noqa: E402
import time  # noqa: E402

from app.services.uploads import SAFE_TOKENS, WINDOW_TOKENS  # noqa: E402
from app.services.terms import TermSet  # noqa: E402
from app.services.agent import run_agent  # noqa: E402

_JOBS: dict[str, dict] = {}
_JOBS_LOCK = threading.Lock()


class ExtractJobRequest(BaseModel):
    corpus_id: str | None = None
    protein_group: str = "K2P channels"
    folder: str | None = None  # library folder to save the run in (None = "General")
    parent: str | None = None  # saved run this one extends with more PDFs
    save: bool = True
    copy_pdfs: bool = False  # also copy the PDFs into the library (they are usually already in the user's folder)
    # The resolved search (proteins + names). When given, the mapping agent plans several full-corpus reads.
    terms: TermSet | None = None
    strategy: str = "auto"  # auto | per_protein | single
    max_requests: int = 12
    concurrency: int = 3
    review: bool = True  # agent re-asks cut/failed reads and proteins that came back empty


def _job_view(job: dict) -> dict:
    out = {k: v for k, v in job.items() if k not in ("result", "_cancel")}
    out["elapsed"] = round((job.get("finished") or time.time()) - job["started"], 1)
    if job.get("result") is not None:
        out["result"] = job["result"]
    return out


@router.post("/jobs")
async def start_extract_job(req: ExtractJobRequest):
    """Start a live Savant extraction and return at once; poll GET /extract/jobs/{id}."""
    corpus = store.get_corpus(req.corpus_id) if req.corpus_id else store.latest_corpus()
    if not corpus:
        raise HTTPException(404, "No corpus loaded. Upload PDFs first.")
    # bigger than one request: split into batches automatically (see services/batching.py)
    batched = corpus.token_count > WINDOW_TOKENS - 50_000
    est = batching.estimate(corpus)
    client = SubQClient(get_settings())  # resolves the browser's key now, inside the request
    if not client.available:
        raise HTTPException(503, "No SubQ API key. Add yours with the key button (top right).")

    job_id = store.new_id("job_")
    job = {
        "job_id": job_id,
        "phase": "reading",  # reading -> reasoning -> writing -> verifying -> done | error
        "started": time.time(),
        "finished": None,
        "protein_group": req.protein_group,
        "papers": len(corpus.papers),
        "pages": sum(p.page_count for p in corpus.papers),
        "tokens": corpus.token_count,
        "output_chars": 0,
        "reasoning_chars": 0,
        "error": None,
        "result": None,
        "saved": None,  # library meta once saved
        "batch": 1,
        "batches": est["batches"] if batched else 1,
        "batches_done": 0,
        "est_cost": est["est_cost"],
        "notes": [],  # warnings shown in the UI (a batch retried or skipped, an answer cut off)
        "agent": None,  # the mapping agent's live state (stage, plan, requests, log) when terms are given
        "_cancel": threading.Event(),
    }
    use_agent = req.terms is not None
    if use_agent:
        job["phase"] = "scouting"
        job["protein_group"] = req.terms.label
    with _JOBS_LOCK:
        _JOBS[job_id] = job

    def progress(p: dict) -> None:
        with _JOBS_LOCK:
            if use_agent:  # the agent names its phases itself
                if p.get("note"):
                    job["notes"].append(p["note"])
                job.update({k: v for k, v in p.items() if k != "note"})
                return
            if p.get("note"):
                job["notes"].append(p["note"])
            job.update({k: v for k, v in p.items() if k not in ("phase", "note")})
            if p.get("phase"):
                job["phase"] = p["phase"]
            elif job.get("output_chars"):
                job["phase"] = "writing"
            elif job.get("reasoning_chars") or time.time() - job["started"] > 20:
                job["phase"] = "reasoning"

    def run() -> None:
        try:
            text = "" if batched else Path(corpus.text_path).read_text(encoding="utf-8")
            with usage.collecting() as rows:
                if use_agent:
                    result = run_agent(
                        corpus, req.terms, client=client, strategy=req.strategy, max_requests=req.max_requests,
                        concurrency=req.concurrency, review=req.review, on_progress=progress, cancel=job["_cancel"],
                    )
                elif batched:
                    result = batching.run_batched(
                        corpus, req.protein_group, client=client, on_progress=progress, cancel=job["_cancel"],
                        job_dir=get_settings().data_dir / "runs" / "batches" / job_id,
                    )
                else:
                    result = run_extraction(
                        text,
                        req.protein_group,
                        paper_count=len(corpus.papers),
                        token_count=corpus.token_count,
                        mode="full_corpus",
                        client=client,
                        on_progress=progress,
                        cancel=job["_cancel"],
                    )
            if job["_cancel"].is_set():
                raise Cancelled()
            try:
                saved = store.save_run(result, corpus.corpus_id)
            except Exception:  # never lose a paid-for result to a storage problem
                logging.getLogger(__name__).exception("could not store run")
                saved = result
            meta = None
            if req.save:
                try:
                    meta = library.save_run(
                        saved, corpus, folder=req.folder, usage_rows=rows,
                        seconds=time.time() - job["started"], parent=req.parent,
                        copy_pdfs=req.copy_pdfs,
                    )
                    saved.run_id = meta["run_id"]
                except Exception:  # the result still reaches the UI
                    logging.getLogger(__name__).exception("could not save run to the library")
            with _JOBS_LOCK:
                job.update(phase="done", finished=time.time(), result=saved.model_dump(mode="json"), saved=meta)
        except Cancelled:
            with _JOBS_LOCK:
                job.update(phase="cancelled", finished=time.time(), error="Cancelled.")
        except Exception as exc:  # surfaced to the UI
            logging.getLogger(__name__).exception("extraction job %s failed", job_id)
            with _JOBS_LOCK:
                cancelled = job["_cancel"].is_set()
                job.update(phase="cancelled" if cancelled else "error", finished=time.time(), error="Cancelled." if cancelled else str(exc))

    threading.Thread(target=run, daemon=True).start()
    with _JOBS_LOCK:
        return _job_view(job)


@router.get("/estimate/{corpus_id}")
async def estimate(corpus_id: str):
    """How many Savant requests a corpus needs and an upper-bound cost, before mapping."""
    corpus = store.get_corpus(corpus_id)
    if not corpus:
        raise HTTPException(404, "Corpus not found.")
    return batching.estimate(corpus)


@router.get("/jobs/{job_id}")
async def extract_job(job_id: str):
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if not job:
            raise HTTPException(404, "Extraction job not found (the backend may have restarted).")
        return _job_view(job)


@router.post("/jobs/{job_id}/cancel")
async def cancel_extract_job(job_id: str):
    """Stop a running extraction: the stream to SubQ is closed right away."""
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if not job:
            raise HTTPException(404, "Extraction job not found.")
        if job["phase"] not in ("done", "error", "cancelled"):
            job["_cancel"].set()
            job.update(phase="cancelled", finished=time.time(), error="Cancelled.")
        return _job_view(job)
