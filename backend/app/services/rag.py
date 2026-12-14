from __future__ import annotations

import re
from dataclasses import dataclass

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from app.config import get_settings
from app.models.schema import ExtractionResult
from app.services.extract import run_extraction
from app.services.pdf_parser import estimate_tokens


@dataclass
class Chunk:
    text: str
    token_count: int


def chunk_corpus(corpus_text: str, *, target_tokens: int = 1200) -> list[Chunk]:
    # Split on page markers when possible
    parts = re.split(r"(?=\[\[DOI:)", corpus_text)
    parts = [p.strip() for p in parts if p.strip()]
    if len(parts) <= 1:
        parts = [corpus_text[i : i + 4000] for i in range(0, len(corpus_text), 4000)]

    chunks: list[Chunk] = []
    buf: list[str] = []
    buf_tokens = 0
    for part in parts:
        t = estimate_tokens(part)
        if buf and buf_tokens + t > target_tokens:
            text = "\n".join(buf)
            chunks.append(Chunk(text=text, token_count=buf_tokens))
            buf, buf_tokens = [], 0
        buf.append(part)
        buf_tokens += t
    if buf:
        text = "\n".join(buf)
        chunks.append(Chunk(text=text, token_count=estimate_tokens(text)))
    return chunks


def retrieve_top_k(
    corpus_text: str,
    query: str,
    *,
    max_tokens: int | None = None,
) -> tuple[str, int, int]:
    settings = get_settings()
    max_tokens = max_tokens or settings.rag_max_tokens
    chunks = chunk_corpus(corpus_text)
    if not chunks:
        return "", 0, 0

    docs = [c.text for c in chunks]
    vectorizer = TfidfVectorizer(stop_words="english", max_features=50000)
    matrix = vectorizer.fit_transform(docs + [query])
    q = matrix[-1]
    sims = cosine_similarity(q, matrix[:-1]).flatten()
    order = sims.argsort()[::-1]

    selected: list[str] = []
    tokens = 0
    used = 0
    for idx in order:
        c = chunks[int(idx)]
        if tokens + c.token_count > max_tokens and selected:
            break
        selected.append(c.text)
        tokens += c.token_count
        used += 1
    return "\n\n".join(selected), tokens, used


def run_rag_baseline(
    corpus_text: str,
    protein_group: str,
    *,
    paper_count: int,
) -> ExtractionResult:
    retrieved, token_count, _ = retrieve_top_k(
        corpus_text,
        f"{protein_group} localization expression immunohistochemistry distribution",
    )
    return run_extraction(
        retrieved,
        protein_group,
        paper_count=paper_count,
        token_count=token_count,
        mode="rag_baseline",
    )


def compare_metrics(full: ExtractionResult, rag: ExtractionResult) -> dict:
    full_dois = {f.source.doi for f in full.findings if f.source.doi}
    rag_dois = {f.source.doi for f in rag.findings if f.source.doi}
    full_verified = sum(1 for f in full.findings if f.quote_verified)
    rag_verified = sum(1 for f in rag.findings if f.quote_verified)

    def cite_acc(result: ExtractionResult) -> float:
        if not result.findings:
            return 0.0
        return round(
            sum(1 for f in result.findings if f.quote_verified) / len(result.findings),
            3,
        )

    return {
        "full_localizations": len(full.findings),
        "rag_localizations": len(rag.findings),
        "full_contradictions": len(full.reconciliation.contradictions),
        "rag_contradictions": len(rag.reconciliation.contradictions),
        "full_citation_accuracy": cite_acc(full),
        "rag_citation_accuracy": cite_acc(rag),
        "full_unique_dois": len(full_dois),
        "rag_unique_dois": len(rag_dois),
        "full_verified_quotes": full_verified,
        "rag_verified_quotes": rag_verified,
        "full_tokens": full.token_count,
        "rag_tokens": rag.token_count,
    }
