from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.config import get_settings
from app.services.extract import run_extraction
from app.services.rag import compare_metrics, run_rag_baseline
from app.services.subq import SubQClient
from app.services import store

router = APIRouter(prefix="/compare", tags=["compare"])


class CompareRequest(BaseModel):
    corpus_id: str | None = None
    protein_group: str = "K2P channels"
    use_cache: bool = True


@router.post("")
async def compare(req: CompareRequest):
    settings = get_settings()
    corpus = store.get_corpus(req.corpus_id) if req.corpus_id else store.latest_corpus()
    # a demo corpus only reuses its own demo's comparison; otherwise demo 1's (or the first one that has it)
    demo_id = store.demo_of_corpus(corpus.source) if corpus else None
    if req.use_cache:
        cached = store.load_demo_comparison(demo_id)
        if cached:
            return cached

    client = SubQClient(settings)
    if not client.available:
        cached = store.load_demo_comparison(demo_id)
        if cached:
            return cached
        raise HTTPException(503, "A SubQ API key is required for a live comparison (add yours in Settings)")

    if not corpus:
        raise HTTPException(404, "No corpus loaded")

    text = Path(corpus.text_path).read_text(encoding="utf-8")
    # Prefer frozen full-corpus demo results when token counts match, to avoid
    # back-to-back mega-requests that can disconnect mid-flight.
    cached_full = store.load_demo_results(demo_id)
    if (
        cached_full
        and cached_full.mode == "full_corpus"
        and cached_full.token_count == corpus.token_count
        and cached_full.protein_group == req.protein_group
    ):
        full = cached_full
        full.mode = "full_corpus"
    else:
        full = run_extraction(
            text,
            req.protein_group,
            paper_count=len(corpus.papers),
            token_count=corpus.token_count,
            mode="full_corpus",
            client=client,
        )
    rag = run_rag_baseline(
        text,
        req.protein_group,
        paper_count=len(corpus.papers),
    )
    metrics = compare_metrics(full, rag)
    payload = {
        "protein_group": req.protein_group,
        "full_corpus": full.model_dump(),
        "rag_baseline": rag.model_dump(),
        "metrics": metrics,
        "chart": {
            "labels": [
                "Localizations",
                "Contradictions",
                "Citation accuracy ×100",
                "Unique DOIs",
            ],
            "full": [
                metrics["full_localizations"],
                metrics["full_contradictions"],
                metrics["full_citation_accuracy"] * 100,
                metrics["full_unique_dois"],
            ],
            "rag": [
                metrics["rag_localizations"],
                metrics["rag_contradictions"],
                metrics["rag_citation_accuracy"] * 100,
                metrics["rag_unique_dois"],
            ],
        },
        "cached": False,
    }
    out = settings.demo_dir / "comparison.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    # Only overwrite demo comparison when explicitly generating; write to data as well
    (settings.data_dir / "comparison_latest.json").write_text(
        json.dumps(payload, indent=2), encoding="utf-8"
    )
    return payload


@router.get("/demo")
async def demo_comparison():
    cached = store.load_demo_comparison()
    if not cached:
        raise HTTPException(404, "demo/comparison.json not found")
    return cached
