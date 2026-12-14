from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import fitz  # PyMuPDF

from app.models.schema import CorpusPaper


PAGE_MARKER_RE = re.compile(r"\[\[DOI:(?P<doi>[^\|\]]+)\s*\|\s*p\.(?P<page>\d+)\]\]")


@dataclass
class ParsedPaper:
    paper: CorpusPaper
    text: str


def estimate_tokens(text: str) -> int:
    """Approximate token count without requiring network for tiktoken encodings."""
    try:
        import tiktoken

        enc = tiktoken.get_encoding("cl100k_base")
        return len(enc.encode(text))
    except Exception:
        # ~4 chars/token heuristic
        return max(1, len(text) // 4)


def parse_pdf(
    path: Path,
    *,
    doi: str = "",
    title: str = "",
    year: int | None = None,
    license_name: str = "",
) -> ParsedPaper:
    doc = fitz.open(path)
    parts: list[str] = []
    marker_doi = doi or path.stem
    for i, page in enumerate(doc, start=1):
        page_text = page.get_text("text") or ""
        parts.append(f"[[DOI:{marker_doi} | p.{i}]]\n{page_text.strip()}\n")
    doc.close()
    text = "\n".join(parts).strip() + "\n"
    paper = CorpusPaper(
        doi=doi or marker_doi,
        title=title or path.stem,
        year=year,
        path=str(path),
        page_count=len(parts),
        char_count=len(text),
        license=license_name,
    )
    return ParsedPaper(paper=paper, text=text)


def parse_pdf_directory(directory: Path) -> tuple[list[CorpusPaper], str, int]:
    papers: list[CorpusPaper] = []
    chunks: list[str] = []
    pdfs = sorted(directory.glob("**/*.pdf"))
    for pdf in pdfs:
        parsed = parse_pdf(pdf, doi=pdf.stem.replace("_", "/"))
        # Prefer DOI-like stem if it contains dots
        if "." in pdf.stem and not pdf.stem.startswith("PMC"):
            parsed.paper.doi = pdf.stem.replace("_", "/")
        papers.append(parsed.paper)
        chunks.append(parsed.text)
    corpus_text = "\n\n===== PAPER BREAK =====\n\n".join(chunks)
    return papers, corpus_text, estimate_tokens(corpus_text)


def extract_page_for_quote(corpus_text: str, quote: str) -> int | None:
    idx = corpus_text.lower().find(quote.lower().strip()[:80])
    if idx < 0:
        return None
    prefix = corpus_text[:idx]
    markers = list(PAGE_MARKER_RE.finditer(prefix))
    if not markers:
        return None
    return int(markers[-1].group("page"))
