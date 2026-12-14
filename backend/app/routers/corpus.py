from __future__ import annotations

import asyncio
import json
import shutil
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel

from app.config import get_settings
from app.models.schema import CorpusState
from app.services.pdf_parser import estimate_tokens, parse_pdf
from app.services import demo, store, uploads

router = APIRouter(prefix="/corpus", tags=["corpus"])


@router.post("/upload")
async def upload_corpus(files: list[UploadFile] = File(...)) -> CorpusState:
    settings = get_settings()
    corpus_id = store.new_id("corpus_")
    dest = settings.data_dir / "uploads" / corpus_id
    dest.mkdir(parents=True, exist_ok=True)

    papers = []
    texts = []
    for upload in files:
        if not upload.filename or not upload.filename.lower().endswith(".pdf"):
            continue
        path = dest / Path(upload.filename).name
        with path.open("wb") as f:
            shutil.copyfileobj(upload.file, f)
        parsed = parse_pdf(path, doi=path.stem, title=path.stem)
        papers.append(parsed.paper)
        texts.append(parsed.text)

    if not papers:
        raise HTTPException(400, "No PDF files uploaded")

    corpus_text = "\n\n===== PAPER BREAK =====\n\n".join(texts)
    text_path = dest / "corpus.txt"
    text_path.write_text(corpus_text, encoding="utf-8")
    state = CorpusState(
        corpus_id=corpus_id,
        papers=papers,
        token_count=estimate_tokens(corpus_text),
        text_path=str(text_path),
        source="upload",
    )
    return store.save_corpus(state)


# ---- batched uploads with background parsing (folders, hundreds of PDFs) ----


class UploadCreate(BaseModel):
    protein_group: str = ""
    base_run: str | None = None  # saved library run to add these PDFs to


@router.post("/uploads")
async def upload_create(req: UploadCreate | None = None):
    """Start an upload. Then send the PDFs in batches to /uploads/{id}/files and call /parse."""
    req = req or UploadCreate()
    return uploads.create(req.protein_group, req.base_run)


@router.post("/uploads/{upload_id}/files")
async def upload_files(upload_id: str, files: list[UploadFile] = File(...)):
    if not uploads.get(upload_id):
        raise HTTPException(404, "Upload not found (the backend may have restarted). Start again.")
    saved = 0
    for f in files:
        if f.filename and await asyncio.to_thread(uploads.add_file, upload_id, f.filename, f.file):
            saved += 1
    return {"saved": saved, **(uploads.get(upload_id) or {})}


@router.post("/uploads/{upload_id}/parse")
async def upload_parse(upload_id: str):
    job = uploads.start_parse(upload_id)
    if not job:
        raise HTTPException(404, "Upload not found (the backend may have restarted). Start again.")
    return job


@router.post("/uploads/{upload_id}/cancel")
async def upload_cancel(upload_id: str):
    job = uploads.cancel(upload_id)
    if not job:
        raise HTTPException(404, "Upload not found.")
    return job


@router.get("/uploads/{upload_id}")
async def upload_status(upload_id: str):
    job = uploads.get(upload_id)
    if not job:
        raise HTTPException(404, "Upload not found (the backend may have restarted). Start again.")
    return job


class FitRequest(BaseModel):
    max_tokens: int = uploads.SAFE_TOKENS


@router.post("/{corpus_id}/fit")
async def fit_corpus(corpus_id: str, req: FitRequest | None = None) -> CorpusState:
    """Keep the first papers that fit one Savant request (default 3.8M tokens)."""
    try:
        return await asyncio.to_thread(uploads.fit_to_window, corpus_id, (req or FitRequest()).max_tokens)
    except FileNotFoundError as exc:
        raise HTTPException(404, "Corpus not found") from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


class DemoRequest(BaseModel):
    subset: Literal["default", "full"] = "default"
    demo: str | None = None  # demo folder id; demo 1 when empty


@router.post("/demo")
async def load_demo_corpus(req: DemoRequest | None = None) -> CorpusState:
    """Load the open-access demo corpus. PDFs must be downloaded first (see /api/demo)."""
    req = req or DemoRequest()
    subset = req.subset
    try:
        did = demo.resolve_id(req.demo)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    meta_path = demo.cache_dir(subset, did) / "corpus_meta.json"
    text_path = demo.cache_dir(subset, did) / "corpus.txt"

    if not (meta_path.exists() and text_path.exists()):
        st = demo.status(did)
        info = st.get("subsets", {}).get(subset, {})
        if not info.get("ready"):
            raise HTTPException(
                409,
                {
                    "code": "demo_pdfs_missing",
                    "message": (
                        f"Demo PDFs not downloaded yet ({info.get('downloaded', 0)}/{info.get('papers', 0)}). "
                        "Click 'Download demo PDFs' first."
                    ),
                    "downloaded": info.get("downloaded", 0),
                    "papers": info.get("papers", 0),
                },
            )
        await asyncio.to_thread(demo.build_cache, subset, None, did)

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    state = CorpusState(
        corpus_id=meta.get("corpus_id", store.new_id("demo_")),
        papers=meta.get("papers", []),
        token_count=meta.get("token_count", 0),
        text_path=str(text_path),
        source=("demo" if subset == "default" else "demo_full") + f":{did}",
    )
    return store.save_corpus(state)


@router.get("/{corpus_id}")
async def get_corpus(corpus_id: str) -> CorpusState:
    state = store.get_corpus(corpus_id)
    if not state:
        raise HTTPException(404, "Corpus not found")
    return state


@router.get("")
async def latest() -> CorpusState:
    state = store.latest_corpus()
    if not state:
        raise HTTPException(404, "No corpus loaded")
    return state
