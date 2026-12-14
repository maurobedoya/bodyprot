from __future__ import annotations

import csv
import io
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse, StreamingResponse

from app.services import store
from app.services.organs import findings_for_organ, organ_heatmap

router = APIRouter(prefix="/results", tags=["results"])


@router.get("/{run_id}")
async def get_results(run_id: str):
    result = store.get_run(run_id)
    if not result:
        raise HTTPException(404, "Run not found")
    return result


@router.get("/{run_id}/heatmap")
async def heatmap(run_id: str):
    result = store.get_run(run_id)
    if not result:
        raise HTTPException(404, "Run not found")
    return organ_heatmap(result)


@router.get("/{run_id}/organ/{organ_id}")
async def organ_view(run_id: str, organ_id: str):
    result = store.get_run(run_id)
    if not result:
        raise HTTPException(404, "Run not found")
    findings = findings_for_organ(result, organ_id)
    return {"organ": organ_id, "findings": findings}


@router.get("/{run_id}/export.csv")
async def export_csv(run_id: str):
    result = store.get_run(run_id)
    if not result:
        raise HTTPException(404, "Run not found")
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "protein",
            "gene",
            "species",
            "organ",
            "tissue",
            "cell_type",
            "subcellular",
            "evidence_type",
            "expression_level",
            "quote",
            "doi",
            "page",
            "year",
            "confidence",
            "quote_verified",
        ]
    )
    for f in result.findings:
        writer.writerow(
            [
                f.protein.name,
                f.protein.gene,
                f.species,
                f.organ,
                f.tissue,
                f.cell_type,
                f.subcellular,
                f.evidence_type,
                f.expression_level,
                f.quote,
                f.source.doi,
                f.source.page,
                f.source.year,
                f.confidence,
                f.quote_verified,
            ]
        )
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="bodyprot_{run_id}.csv"'},
    )


@router.get("/{run_id}/export.json")
async def export_json(run_id: str):
    result = store.get_run(run_id)
    if not result:
        raise HTTPException(404, "Run not found")
    return result


@router.get("/{run_id}/report.html", response_class=HTMLResponse)
async def export_html(run_id: str):
    result = store.get_run(run_id)
    if not result:
        raise HTTPException(404, "Run not found")
    rows = []
    for f in result.findings:
        rows.append(
            f"<tr><td>{f.protein.name}</td><td>{f.organ}</td><td>{f.tissue}</td>"
            f"<td>{f.cell_type}</td><td>{f.species}</td>"
            f"<td><blockquote>{f.quote}</blockquote>"
            f"<small>{f.source.doi} p.{f.source.page}</small></td></tr>"
        )
    html = f"""<!doctype html>
<html><head><meta charset="utf-8"><title>BodyProt report {run_id}</title>
<style>
body{{font-family:system-ui,sans-serif;margin:2rem;background:#0f1419;color:#e8eef5}}
table{{border-collapse:collapse;width:100%}} th,td{{border:1px solid #334;padding:.5rem;vertical-align:top}}
blockquote{{margin:0;font-size:.9rem;opacity:.9}}
</style></head><body>
<h1>BodyProt localization report</h1>
<p>Group: {result.protein_group} · Papers: {result.paper_count} · Tokens: {result.token_count} · Mode: {result.mode}</p>
<table><thead><tr><th>Protein</th><th>Organ</th><th>Tissue</th><th>Cell</th><th>Species</th><th>Citation</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>
</body></html>"""
    return HTMLResponse(html)
