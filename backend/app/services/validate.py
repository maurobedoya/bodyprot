from __future__ import annotations

import re

from app.models.schema import ExtractionResult, Finding

# Quotes are matched against a word-shingle index built once per corpus, so validating F
# findings over a corpus of C characters costs O(C + total quote length) instead of
# O(F * C). The old per-quote re-normalisation of the whole corpus took 13 min for
# 600 quotes over 300 papers (5.6M tokens); the index takes about 3 s. Matching ignores
# punctuation, so PDF artefacts like "K + channel" or "(DRG)18" no longer reject real quotes.
_SHINGLE = 6  # words per shingle; quotes shorter than this fall back to a substring scan


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower()).strip()


_WORD = re.compile(r"\w+")


def _words(normalized: str) -> list[str]:
    # Word tokens without punctuation, so "membrane." in the corpus matches "membrane" in a quote
    return _WORD.findall(normalized)


def _shingles(words: list[str]) -> list[int]:
    return [hash(" ".join(words[i : i + _SHINGLE])) for i in range(len(words) - _SHINGLE + 1)]


class CorpusIndex:
    """Normalised corpus text plus a set of word-shingle hashes, built once."""

    def __init__(self, corpus_text: str) -> None:
        self.text = _normalize(corpus_text)
        self.shingles = set(_shingles(_words(self.text)))

    def contains(self, fragment: str) -> bool:
        words = _words(fragment)
        if len(words) < _SHINGLE:
            return fragment in self.text
        return all(h in self.shingles for h in _shingles(words))


_last_index: tuple[int, int, CorpusIndex] | None = None


def corpus_index(corpus_text: str) -> CorpusIndex:
    """Return a cached index for this corpus (one entry: the corpus being validated)."""
    global _last_index
    key = (len(corpus_text), hash(corpus_text))
    if _last_index is None or _last_index[:2] != key:
        _last_index = (*key, CorpusIndex(corpus_text))
    return _last_index[2]


def quote_in_corpus(quote: str, corpus_text: str | CorpusIndex) -> bool:
    q = _normalize(quote)
    if len(q) < 12:
        return False
    index = corpus_text if isinstance(corpus_text, CorpusIndex) else corpus_index(corpus_text)
    if index.contains(q):
        return True
    # Soft match: first 60 chars of the quote (whole words only for the shingle check)
    prefix = q[:60]
    if len(q) > 60 and q[60] != " ":
        prefix = prefix.rsplit(" ", 1)[0]
    return index.contains(prefix)


def validate_findings(result: ExtractionResult, corpus_text: str) -> ExtractionResult:
    index = corpus_index(corpus_text)
    kept: list[Finding] = []
    for finding in result.findings:
        ok = quote_in_corpus(finding.quote, index)
        finding.quote_verified = ok
        if not ok:
            finding.confidence = "low"
        # Drop clearly hallucinated citations with no quote match and empty doi
        if not ok and not finding.source.doi:
            continue
        kept.append(finding)
    result.findings = kept
    return result
