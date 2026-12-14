"""Map a corpus that is bigger than one Savant request, without the user doing anything extra.

1. Split the papers into batches of at most ~3.8M tokens, as even in size as possible. Papers on the
   same topic (the gene/protein symbol in the title, e.g. TREK-1, KCNK3) are kept in the same batch, so
   Savant still compares related papers with each other.
2. Run the normal extraction on each batch (quotes are checked against that batch's text).
3. Merge: findings and properties from every batch, duplicates removed.
4. Reconcile: one short Savant call over the merged findings (not the papers) to write consensus,
   contradictions and gaps across batches. If it fails, the per-batch reconciliations are kept.
"""
from __future__ import annotations

import json
import logging
import math
import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable

from app.config import get_settings
from app.models.schema import EXTRACTION_JSON_SCHEMA, CorpusPaper, CorpusState, ExtractionResult, Reconciliation
from app.services import usage
from app.services.extract import run_extraction
from app.services.pdf_parser import estimate_tokens
from app.services.subq import Cancelled, SubQClient
from app.services.uploads import BREAK, SAFE_TOKENS

logger = logging.getLogger(__name__)

OUTPUT_TOKENS_PER_BATCH = 60_000  # reasoning + JSON, for the estimate only (benchmarks: 30-90k)
RECONCILE_INPUT_CAP = 600_000  # characters of merged findings sent to the reconcile pass

_SYMBOL = re.compile(r"\b(?:K2P\d+(?:\.\d+)?|KCNK\d+|T[A-Z]{2,4}K?-\d|TREK-?\d|TASK-?\d|TWIK-?\d|THIK-?\d|TALK-?\d|TRAAK|TRESK|[A-Z][A-Z0-9]{2,}\d)\b")


def _topic(p: CorpusPaper) -> str:
    """Topic key for grouping: the first gene/protein-like symbol in the title, else ''."""
    m = _SYMBOL.search(p.title or "")
    return re.sub(r"[-\s]", "", m.group(0)).upper() if m else ""


def paper_texts(corpus: CorpusState) -> list[tuple[CorpusPaper, str]]:
    """Each paper with its own text (from texts/<stem>.txt, else split from the corpus file)."""
    root = Path(corpus.text_path).parent
    out: list[tuple[CorpusPaper, str]] = []
    missing = False
    for p in corpus.papers:
        t = root / "texts" / f"{Path(p.path).stem}.txt"
        if t.exists():
            out.append((p, t.read_text(encoding="utf-8")))
        else:
            missing = True
            break
    if not missing:
        return out
    parts = Path(corpus.text_path).read_text(encoding="utf-8").split(BREAK)
    if len(parts) != len(corpus.papers):
        raise RuntimeError("Cannot split this corpus into papers (paper texts are missing).")
    return list(zip(corpus.papers, parts))


def plan(corpus: CorpusState, max_tokens: int = SAFE_TOKENS) -> list[list[tuple[CorpusPaper, str, int]]]:
    """Batches of (paper, text, tokens), each under max_tokens, sizes balanced, topics kept together.

    Papers are ordered by topic (biggest topic first, unknown topic last), then cut into contiguous
    runs at the balanced size, so a topic is only split where a cut has to fall inside it."""
    items = [(p, t, p.tokens or estimate_tokens(t)) for p, t in paper_texts(corpus)]
    if not items:
        return []
    groups: dict[str, list] = defaultdict(list)
    for it in items:
        groups[_topic(it[0])].append(it)
    order = [it for _, members in sorted(groups.items(), key=lambda kv: (kv[0] == "", -sum(x[2] for x in kv[1]))) for it in members]
    total = sum(x[2] for x in order)
    n = max(1, math.ceil(total / max_tokens))
    while True:
        target = total / n
        batches: list[list] = [[]]
        size = 0
        for it in order:
            if batches[-1] and (size + it[2] > max_tokens or (size >= target and len(batches) < n)):
                batches.append([])
                size = 0
            batches[-1].append(it)
            size += it[2]
        if len(batches) <= n or n > len(order):
            return batches
        n += 1


def estimate(corpus: CorpusState) -> dict[str, Any]:
    """Batches and an upper-bound cost estimate (no cache discount assumed)."""
    total = corpus.token_count
    n = max(1, math.ceil(total / SAFE_TOKENS))
    reconcile_in = 150_000 if n > 1 else 0
    out_tokens = OUTPUT_TOKENS_PER_BATCH * n + (40_000 if n > 1 else 0)
    return {
        "batches": n,
        "tokens": total,
        "est_cost": round(usage.cost(total + reconcile_in, 0, out_tokens), 2),
        "currency": "USD",
    }


def _key(f: dict) -> tuple:
    prot = (f.get("protein") or {}).get("name", "").lower()
    src = (f.get("source") or {}).get("doi", "").lower()
    where = tuple((f.get(k) or "").lower().strip() for k in ("organ", "tissue", "cell_type", "subcellular"))
    quote = re.sub(r"\W+", " ", (f.get("quote") or "").lower()).strip()[:160]
    return (prot, src, where, quote)


def merge(results: list[ExtractionResult], protein_group: str, papers: int, tokens: int) -> ExtractionResult:
    findings, seen = [], set()
    for r in results:
        for f in r.findings:
            d = f.model_dump()
            k = _key(d)
            if k in seen:
                continue
            seen.add(k)
            findings.append(f)
    props: dict[str, Any] = {}
    for r in results:
        for p in r.properties:
            name = p.protein.name.lower()
            if name not in props:
                props[name] = p.model_copy(deep=True)
                continue
            have = props[name]
            have.unitary_conductance = have.unitary_conductance or p.unitary_conductance
            have.ion_selectivity = have.ion_selectivity or p.ion_selectivity
            for attr in ("gating_modulators", "disease_associations"):
                cur = getattr(have, attr)
                vals = {c.value.lower() for c in cur}
                cur.extend(c for c in getattr(p, attr) if c.value.lower() not in vals)
    rec = Reconciliation()
    for r in results:
        rec.consensus.extend(r.reconciliation.consensus)
        rec.contradictions.extend(r.reconciliation.contradictions)
        rec.gaps.extend(r.reconciliation.gaps)
    base = results[0]
    return ExtractionResult(
        notes=[x for r in results for x in r.notes],
        protein_group=protein_group,
        findings=findings,
        properties=list(props.values()),
        reconciliation=rec,
        paper_count=papers,
        token_count=tokens,
        model=base.model,
        mode="full_corpus",
    )


def reconcile(result: ExtractionResult, client: SubQClient, cancel=None, on_progress=None) -> Reconciliation:
    """Cross-batch consensus / contradictions / gaps from the merged findings (short call)."""
    rows = [
        {
            "protein": f.protein.name,
            "species": f.species,
            "where": " / ".join(x for x in (f.organ, f.tissue, f.cell_type, f.subcellular) if x),
            "evidence": f.evidence_type,
            "level": f.expression_level,
            "doi": f.source.doi,
            "quote": f.quote[:220],
        }
        for f in result.findings
    ]
    body = json.dumps(rows, ensure_ascii=False)[:RECONCILE_INPUT_CAP]
    schema = EXTRACTION_JSON_SCHEMA["properties"]["reconciliation"]
    messages = [
        {
            "role": "system",
            "content": (
                "You reconcile protein localization findings that were extracted from several batches of papers. "
                "Use only the findings given. Quote only text that appears in them, and cite their DOIs."
            ),
        },
        {
            "role": "user",
            "content": (
                f"Protein group: {result.protein_group}\n"
                f"{len(rows)} findings from {result.paper_count} papers, extracted in separate batches. "
                "Write the consensus (localizations supported by several papers, with how many), the contradictions "
                "(conflicting localizations, with the conflicting quotes and DOIs) and the gaps (what is missing).\n\n"
                f"FINDINGS (JSON):\n{body}"
            ),
        },
    ]
    raw = client.structured_json(
        messages,
        schema,
        schema_name="bodyprot_reconciliation",
        reasoning_effort="medium",
        max_tokens=48000,
        on_progress=on_progress,
        cancel=cancel,
    )
    return Reconciliation.model_validate(raw)


def _save_partial(job_dir: Path | None, name: str, result: ExtractionResult) -> None:
    if job_dir is None:
        return
    try:
        job_dir.mkdir(parents=True, exist_ok=True)
        (job_dir / f"{name}.json").write_text(result.model_dump_json(), encoding="utf-8")
    except Exception:
        logger.exception("could not save batch result")


def run_batched(
    corpus: CorpusState,
    protein_group: str,
    *,
    client: SubQClient,
    on_progress: Callable[[dict], None] | None = None,
    cancel=None,
    job_dir: Path | None = None,
) -> ExtractionResult:
    """Every finished batch is kept (and written to job_dir): a batch that fails is split in two and
    retried once; if it still fails it is skipped with a note, and the other batches still count."""
    batches = plan(corpus)
    n = len(batches)
    results: list[ExtractionResult] = []
    notes: list[str] = []
    last_error: Exception | None = None

    def emit(p: dict) -> None:
        if on_progress:
            on_progress(p)

    def one(batch: list, label: str, info: dict, depth: int = 0) -> list[ExtractionResult]:
        nonlocal last_error
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        info = {**info, "batch_papers": len(batch), "batch_tokens": sum(x[2] for x in batch),
                "batch_pages": sum(x[0].page_count for x in batch)}

        def prog(p: dict) -> None:
            emit({**p, **info})

        prog({"phase": "reading", "output_chars": 0, "reasoning_chars": 0})
        try:
            r = run_extraction(
                BREAK.join(t for _, t, _ in batch),
                protein_group,
                paper_count=len(batch),
                token_count=info["batch_tokens"],
                client=client,
                on_progress=prog,
                cancel=cancel,
            )
        except Cancelled:
            raise
        except Exception as exc:  # keep going: split the batch, or skip it
            last_error = exc
            logger.exception("batch %s failed", label)
            if depth == 0 and len(batch) > 1:
                half = len(batch) // 2
                emit({"note": f"Batch {label} failed ({exc}); retrying it as two smaller requests."})
                return one(batch[:half], f"{label}a", info, 1) + one(batch[half:], f"{label}b", info, 1)
            notes.append(f"Batch {label} ({len(batch)} papers) failed and was skipped: {exc}")
            emit({"note": notes[-1]})
            return []
        _save_partial(job_dir, f"batch_{label}", r)
        if r.notes:
            notes.extend(f"Batch {label}: {x}" for x in r.notes)
            emit({"note": notes[-1]})
        return [r]

    for i, batch in enumerate(batches):
        results += one(batch, str(i + 1), {"batch": i + 1, "batches": n})
        emit({"batches_done": i + 1, "findings_so_far": sum(len(r.findings) for r in results)})
    if not results:
        raise RuntimeError(f"Every batch failed. Last error: {last_error}")
    merged = merge(results, protein_group, len(corpus.papers), corpus.token_count)
    merged.notes = notes
    _save_partial(job_dir, "merged", merged)
    if n > 1:
        emit({"phase": "reconciling", "output_chars": 0, "reasoning_chars": 0})
        try:
            merged.reconciliation = reconcile(merged, client, cancel=cancel, on_progress=on_progress)
        except Cancelled:
            raise
        except Exception as exc:  # keep the per-batch reconciliations
            logger.exception("cross-batch reconcile failed")
            merged.notes.append(f"The final cross-batch reconciliation failed ({exc}); per-batch summaries are shown.")
    return merged
