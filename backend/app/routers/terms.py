"""Search box support: autocomplete and resolution of proteins and gene groups (HGNC + UniProt)."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.services import terms

router = APIRouter(prefix="/terms", tags=["terms"])


@router.get("/suggest")
async def suggest(q: str = "", limit: int = 8) -> list[terms.Suggestion]:
    try:
        return await asyncio.to_thread(terms.suggest, q, max(1, min(limit, 20)))
    except Exception as exc:  # first run without internet: no reference data yet
        raise HTTPException(503, f"Protein reference data is not available yet ({exc}).") from exc


class ResolveRequest(BaseModel):
    query: str
    pick: str | None = None


@router.post("/resolve")
async def resolve(req: ResolveRequest) -> terms.TermSet:
    try:
        return await asyncio.to_thread(terms.resolve, req.query, req.pick)
    except Exception as exc:
        raise HTTPException(503, f"Could not resolve “{req.query}” ({exc}).") from exc


@router.get("/member/{symbol}")
async def member(symbol: str) -> terms.Member:
    m = await asyncio.to_thread(terms.member, symbol)
    if not m:
        raise HTTPException(404, f"{symbol} is not an approved human protein-coding gene symbol.")
    return m


@router.get("/status")
async def status():
    return terms.status()
