from __future__ import annotations

from app.config import get_settings
from app.models.schema import EXTRACTION_JSON_SCHEMA, ExtractionResult
from app.services.subq import SubQClient
from app.services.validate import validate_findings


SYSTEM_PROMPT = """You are BodyProt's scientific extraction engine.
Extract protein localization and properties ONLY from the provided corpus text.
Every finding MUST include an exact quote that appears in the corpus and a page from the [[DOI:... | p.N]] markers.
Use ontology IDs when feasible (UBERON, CL, GO CC); otherwise leave empty strings.
Never invent papers, DOIs, pages, or quotes.
If a field is unknown, use an empty string or a neutral placeholder that the schema allows.
Reconcile across papers: consensus, contradictions (with conflicting quotes), and gaps.
"""


def build_extraction_messages(corpus_text: str, protein_group: str) -> list[dict]:
    user = (
        f"Protein / transporter group of interest: {protein_group}\n\n"
        "Read the FULL corpus below in one pass. Extract localizations "
        "(organ, tissue, cell type, subcellular), evidence type, expression level, "
        "species, and properties (conductance, selectivity, gating, disease), "
        "then reconcile consensus/contradictions/gaps.\n\n"
        "===== CORPUS START =====\n"
        f"{corpus_text}\n"
        "===== CORPUS END =====\n"
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user},
    ]


def run_extraction(
    corpus_text: str,
    protein_group: str,
    *,
    paper_count: int,
    token_count: int,
    mode: str = "full_corpus",
    client: SubQClient | None = None,
    on_progress=None,
    cancel=None,
) -> ExtractionResult:
    settings = get_settings()
    client = client or SubQClient(settings)
    messages = build_extraction_messages(corpus_text, protein_group)
    raw = client.structured_json(
        messages,
        EXTRACTION_JSON_SCHEMA,
        schema_name="bodyprot_extraction",
        reasoning_effort=settings.reasoning_effort_extract,
        prompt_cache_key=settings.prompt_cache_key,
        # Reasoning tokens count against max_tokens: at 32k, reasoning alone can use the whole
        # budget (finish_reason=length, 0 findings). 128k left room in every benchmark run.
        max_tokens=128000,
        on_progress=on_progress,
        cancel=cancel,
    )
    result = ExtractionResult(
        protein_group=protein_group,
        findings=raw.get("findings", []),
        properties=raw.get("properties", []),
        reconciliation=raw.get("reconciliation", {}),
        paper_count=paper_count,
        token_count=token_count,
        model=settings.subq_model,
        mode=mode,  # type: ignore[arg-type]
    )
    if raw.get("_truncated"):
        result.notes.append(
            f"Savant's answer was cut off (finish_reason={raw['_truncated']}) after {len(result.findings)} complete "
            "localizations; they are kept, but some papers may be missing and the reconciliation was not written."
        )
    if on_progress:
        on_progress({"phase": "verifying"})
    return validate_findings(result, corpus_text)
