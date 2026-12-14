from __future__ import annotations

import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse, Response

from app.services.structures import resolve_structure

router = APIRouter(prefix="/structures", tags=["structures"])


@router.get("/{gene_or_uniprot}")
async def structure(gene_or_uniprot: str):
    try:
        data = await resolve_structure(gene_or_uniprot)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, f"Structure lookup failed: {exc}") from exc
    if not data.get("preferred") and not data.get("uniprot"):
        raise HTTPException(404, "No structure or UniProt entry found")
    return data


@router.get("/{gene_or_uniprot}/pdb")
async def structure_pdb(gene_or_uniprot: str):
    """Proxy PDB/CIF text so the frontend can render with Three.js (avoids CORS)."""
    data = await resolve_structure(gene_or_uniprot)
    preferred = data.get("preferred") or {}
    url = (
        preferred.get("download_url")
        or preferred.get("model_url")
        or preferred.get("pdb_url")
        or preferred.get("cif_url")
    )
    if not url:
        raise HTTPException(404, "No downloadable structure URL")

    async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
        r = await client.get(url)
        if r.status_code != 200:
            raise HTTPException(502, f"Failed to fetch structure file ({r.status_code})")
        content_type = "chemical/x-pdb"
        if "cif" in url.lower():
            content_type = "chemical/x-cif"
        return Response(content=r.content, media_type=content_type)
