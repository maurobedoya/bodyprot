from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.services import demo

router = APIRouter(prefix="/demo", tags=["demo"])


class DownloadRequest(BaseModel):
    subset: Literal["default", "full"] = "default"
    demo: str | None = None  # demo folder id; demo 1 when empty


@router.get("/list")
async def demo_list():
    """Every demo (demo 1 first): manifest summary, PDFs on disk, download progress."""
    return demo.list_status()


@router.get("/status")
async def demo_status(id: str | None = None):
    """Manifest summary + how many demo PDFs are on disk + download job progress."""
    try:
        return demo.status(id)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post("/download")
async def demo_download(req: DownloadRequest):
    """Start (or join) the background download of the demo PDFs from PMC Open Access."""
    try:
        return demo.start_download(req.subset, req.demo)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
