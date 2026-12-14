from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.config import get_settings
from app.models.schema import CorpusState
from app.services.subq import SubQClient
from app.services import library, store, usage

router = APIRouter(prefix="/chat", tags=["chat"])


class ChatRequest(BaseModel):
    message: str
    corpus_id: str | None = None
    run_id: str | None = None  # saved library run: the Q&A and its cost are kept with it


class ChatResponse(BaseModel):
    answer: str
    corpus_id: str | None = None
    cached_fallback: bool = False
    usage: dict | None = None


def _resolve_corpus_text(corpus_id: str | None) -> tuple[str, str]:
    settings = get_settings()
    corpus = store.get_corpus(corpus_id) if corpus_id else store.latest_corpus()
    if corpus and Path(corpus.text_path).exists():
        return Path(corpus.text_path).read_text(encoding="utf-8"), corpus.corpus_id

    from app.services import demo

    caches = [demo.cache_dir("default", d) / "corpus.txt" for d in demo.demo_ids()]
    demo_cache = next((c for c in caches if c.exists()), None)
    if demo_cache is not None:
        state = CorpusState(
            corpus_id=store.new_id("demo_"),
            papers=[],
            token_count=0,
            text_path=str(demo_cache),
            source="demo",
        )
        store.save_corpus(state)
        return demo_cache.read_text(encoding="utf-8"), state.corpus_id

    raise FileNotFoundError("no corpus")


@router.post("", response_model=ChatResponse)
async def chat(req: ChatRequest) -> ChatResponse:
    settings = get_settings()
    if not req.message.strip():
        raise HTTPException(400, "Message is required")

    client = SubQClient(settings)
    try:
        corpus_text, corpus_id = await asyncio.to_thread(_resolve_corpus_text, req.corpus_id)
    except FileNotFoundError as exc:
        raise HTTPException(
            404,
            "No corpus loaded. Click Load demo first, or upload PDFs.",
        ) from exc

    if not client.available:
        return ChatResponse(
            answer=(
                "No SubQ API key yet (add yours in Settings). From the cached demo extract: TREK-1/KCNK2 "
                "localizes to hippocampus and DRG — see Evidence for DOI + page quotes."
            ),
            corpus_id=corpus_id,
            cached_fallback=True,
        )

    # Keep chat snappy: large but bounded context + prompt cache key.
    max_chars = 600_000
    if len(corpus_text) > max_chars:
        corpus_text = corpus_text[:max_chars] + "\n\n[corpus truncated for chat turn]\n"

    messages = [
        {
            "role": "system",
            "content": (
                "You are BodyProt's corpus assistant. Answer ONLY from the corpus. "
                "Every factual claim must cite DOI and page from [[DOI:... | p.N]] markers. "
                "Be concise (under 180 words). If unknown, say so."
            ),
        },
        {
            "role": "user",
            "content": (
                f"===== CORPUS START =====\n{corpus_text}\n===== CORPUS END =====\n\n"
                f"Question: {req.message}"
            ),
        },
    ]

    def _run() -> tuple[str, dict | None]:
        completion = client.chat_completion(
            messages,
            reasoning_effort=settings.reasoning_effort_chat,
            prompt_cache_key=settings.prompt_cache_key,
            max_tokens=4000,
            stream=False,
            kind="ask",
        )
        choices = getattr(completion, "choices", None) or []
        if not choices:
            raise RuntimeError(f"Empty completion: {completion}")
        message = choices[0].message
        text = (getattr(message, "content", None) or "").strip()
        if not text:
            # Some SDK shapes put text elsewhere
            text = str(message).strip()
        return text or "No answer returned from Savant.", usage.normalize(getattr(completion, "usage", None))

    try:
        answer, used = await asyncio.to_thread(_run)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, f"Chat failed: {exc}") from exc

    run_id = req.run_id or (corpus_id[4:] if corpus_id and corpus_id.startswith("lib_") else None)
    if run_id:
        await asyncio.to_thread(library.add_ask, run_id, req.message, answer, used)
    return ChatResponse(answer=answer, corpus_id=corpus_id, cached_fallback=False, usage=used)
