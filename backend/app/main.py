from __future__ import annotations

import os
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from app.config import ROOT, get_settings
from app.routers import chat, compare, corpus, demo, extract, library, results, structures, terms
from app.services import keys, store, usage
from app.services import terms as terms_service
from app.services.subq import SubQClient

settings = get_settings()
store.init_db()

app = FastAPI(
    title="BodyProt",
    description="Long-context protein localization atlas powered by SubQ Savant",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(corpus.router, prefix="/api")
app.include_router(demo.router, prefix="/api")
app.include_router(extract.router, prefix="/api")
app.include_router(results.router, prefix="/api")
app.include_router(chat.router, prefix="/api")
app.include_router(compare.router, prefix="/api")
app.include_router(structures.router, prefix="/api")
app.include_router(library.router, prefix="/api")
app.include_router(terms.router, prefix="/api")
terms_service.warm()


@app.middleware("http")
async def subq_key_from_header(request: Request, call_next):
    """Use the browser's own SubQ key (X-SubQ-Key) for this request, if sent."""
    token = keys.set_request_key(request.headers.get(keys.HEADER, ""))
    try:
        return await call_next(request)
    finally:
        keys.reset_request_key(token)


@app.get("/api/health")
async def health():
    client = SubQClient(settings)
    return {
        "ok": True,
        "subq_configured": client.available,
        "key_source": client.key_source,
        "server_key": bool(settings.subq_api_key),
        "model": settings.subq_model,
        "demo_results": store.load_demo_results() is not None,
    }


@app.post("/api/settings/verify-key")
async def verify_key():
    """Check the key in effect (browser header, else .env) against the SubQ API."""
    key, source = keys.resolve(settings.subq_api_key)
    if not key:
        return {"ok": False, "source": None, "message": "No API key provided."}
    # /models is public on SubQ, so it can't validate a key. Listing files needs
    # auth and costs no tokens.
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            r = await client.get(
                settings.subq_base_url.rstrip("/") + "/files",
                headers={"Authorization": f"Bearer {key}"},
            )
    except httpx.HTTPError as exc:
        return {"ok": False, "source": source, "message": f"Could not reach SubQ: {exc.__class__.__name__}"}
    if r.status_code == 200:
        return {"ok": True, "source": source, "message": "Key accepted by SubQ."}
    if r.status_code in (401, 403):
        return {"ok": False, "source": source, "message": "SubQ rejected this key. Check it was copied in full."}
    return {"ok": False, "source": source, "message": f"SubQ answered HTTP {r.status_code}."}


@app.get("/api/usage")
async def usage_summary():
    """Tokens used by every Savant request (this backend session and all time) with estimated cost."""
    return usage.summary()


@app.delete("/api/usage")
async def usage_clear():
    usage.clear()
    return usage.summary()


# ---------------------------------------------------------------- built frontend
# One process serves the API and the built UI (frontend/dist) on one port: this is how the installed
# app runs. In development Vite serves the UI instead, so this only kicks in when a build exists.
STATIC_DIR = Path(os.environ.get("BODYPROT_STATIC_DIR") or ROOT / "frontend" / "dist")

if (STATIC_DIR / "index.html").is_file() and os.environ.get("BODYPROT_SERVE_UI", "1") != "0":
    _static_root = STATIC_DIR.resolve()

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(status_code=404)
        target = (_static_root / path).resolve()
        if path and target.is_file() and target.is_relative_to(_static_root):
            # hashed bundles can be cached forever; everything else is re-checked
            cache = "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
            return FileResponse(target, headers={"Cache-Control": cache})
        return FileResponse(_static_root / "index.html", headers={"Cache-Control": "no-cache"})
