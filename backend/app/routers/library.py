"""History of saved runs: GET/PUT the output folder, list folders and runs, reopen, move, delete."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.services import library

router = APIRouter(prefix="/library", tags=["library"])


class RootRequest(BaseModel):
    root: str


class FolderRequest(BaseModel):
    name: str


@router.get("")
async def overview(folder: str | None = None):
    cfg = await asyncio.to_thread(library.config)
    try:
        folders = await asyncio.to_thread(library.folders)
        runs = await asyncio.to_thread(library.runs, folder)
        error = None
    except OSError as exc:
        folders, runs, error = [], [], f"Cannot read the output folder: {exc}"
    return {"config": cfg, "folders": folders, "runs": runs, "error": error}


@router.put("/root")
async def set_root(req: RootRequest):
    try:
        return await asyncio.to_thread(library.set_root, req.root)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/folders")
async def create_folder(req: FolderRequest):
    return await asyncio.to_thread(library.create_folder, req.name)


@router.post("/runs/{run_id}/open")
async def open_run(run_id: str):
    try:
        return await asyncio.to_thread(library.open_run, run_id)
    except FileNotFoundError as exc:
        raise HTTPException(404, "Saved run not found in the output folder.") from exc


@router.post("/runs/{run_id}/move")
async def move_run(run_id: str, req: FolderRequest):
    try:
        return await asyncio.to_thread(library.move_run, run_id, req.name)
    except FileNotFoundError as exc:
        raise HTTPException(404, "Saved run not found.") from exc


@router.delete("/runs/{run_id}")
async def delete_run(run_id: str):
    try:
        await asyncio.to_thread(library.delete_run, run_id)
    except FileNotFoundError as exc:
        raise HTTPException(404, "Saved run not found.") from exc
    return {"ok": True}
