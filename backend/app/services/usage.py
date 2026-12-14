"""Token usage log for every SubQ request, with an estimated cost.

Each Savant call appends one JSON line to data/usage.jsonl with the `usage` object SubQ returns
(prompt_tokens, prompt_tokens_details.cached_tokens, completion_tokens,
completion_tokens_details.reasoning_tokens, total_tokens). SubQ returns no cost field, so the cost
is estimated here from the per-1M-token list prices in Settings (see config.py).
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

from app.config import get_settings

_LOCK = threading.Lock()
_TLS = threading.local()
# One id per backend process: "this session" in the UI.
SESSION_ID = time.strftime("%Y%m%d-%H%M%S")


def _path() -> Path:
    return get_settings().data_dir / "usage.jsonl"


def _get(obj: Any, name: str) -> Any:
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj.get(name)
    return getattr(obj, name, None)


def _int(v: Any) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def prices() -> dict[str, Any]:
    s = get_settings()
    return {
        "input_per_m": s.price_input_per_m,
        "cached_input_per_m": s.price_cached_input_per_m,
        "output_per_m": s.price_output_per_m,
        "currency": "USD",
        "source": s.price_source,
        "note": s.price_note,
    }


def cost(prompt: int, cached: int, completion: int) -> float:
    p = prices()
    uncached = max(prompt - cached, 0)
    return (uncached * p["input_per_m"] + cached * p["cached_input_per_m"] + completion * p["output_per_m"]) / 1_000_000


def normalize(usage: Any) -> dict[str, Any] | None:
    """SubQ `usage` (SDK object or dict) -> flat token counts + estimated cost."""
    if usage is None:
        return None
    prompt = _int(_get(usage, "prompt_tokens"))
    completion = _int(_get(usage, "completion_tokens"))
    cached = _int(_get(_get(usage, "prompt_tokens_details"), "cached_tokens"))
    reasoning = _int(_get(_get(usage, "completion_tokens_details"), "reasoning_tokens"))
    total = _int(_get(usage, "total_tokens")) or prompt + completion
    return {
        "prompt_tokens": prompt,
        "cached_tokens": cached,
        "completion_tokens": completion,
        "reasoning_tokens": reasoning,
        "total_tokens": total,
        "cost_usd": round(cost(prompt, cached, completion), 6),
    }


def record(kind: str, model: str, usage: Any, *, seconds: float | None = None, key_source: str | None = None) -> dict[str, Any] | None:
    """Store one request's usage. None is ignored."""
    counts = normalize(usage)
    if counts is None:
        return None
    row = {
        "ts": time.time(),
        "session": SESSION_ID,
        "kind": kind,
        "model": model,
        **counts,
        "seconds": round(seconds, 1) if seconds is not None else None,
        "key_source": key_source,
    }
    sink = getattr(_TLS, "sink", None)
    if sink is not None:  # a run in this thread wants its own usage (see collecting())
        sink.append(row)
    with _LOCK:
        path = _path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
    return row


def _totals(rows: list[dict[str, Any]]) -> dict[str, Any]:
    keys = ("prompt_tokens", "cached_tokens", "completion_tokens", "reasoning_tokens", "total_tokens")
    out: dict[str, Any] = {k: sum(r.get(k, 0) for r in rows) for k in keys}
    out["requests"] = len(rows)
    # recompute with today's prices so a price change applies to the whole log
    out["cost_usd"] = round(sum(cost(r["prompt_tokens"], r["cached_tokens"], r["completion_tokens"]) for r in rows), 6)
    return out


def summary(limit: int = 200) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    path = _path()
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    for r in rows:
        r["cost_usd"] = round(cost(r["prompt_tokens"], r["cached_tokens"], r["completion_tokens"]), 6)
    session = [r for r in rows if r.get("session") == SESSION_ID]
    return {
        "session_id": SESSION_ID,
        "prices": prices(),
        "session": _totals(session),
        "all_time": _totals(rows),
        "requests": list(reversed(rows))[:limit],
        "console_url": "https://console.subq.ai",
    }


def clear() -> None:
    with _LOCK:
        _path().unlink(missing_ok=True)


class collecting:
    """`with usage.collecting() as rows:` gathers the rows recorded by this thread (one run's cost)."""

    def __enter__(self) -> list[dict[str, Any]]:
        self.rows: list[dict[str, Any]] = []
        self.prev = getattr(_TLS, "sink", None)
        _TLS.sink = self.rows
        return self.rows

    def __exit__(self, *exc: Any) -> None:
        _TLS.sink = self.prev


def current_sink() -> list[dict[str, Any]] | None:
    """The rows list of the run in this thread, to hand to worker threads (see use_sink)."""
    return getattr(_TLS, "sink", None)


class use_sink:
    """`with usage.use_sink(rows):` in a worker thread records into a run's rows from another thread."""

    def __init__(self, rows: list[dict[str, Any]] | None) -> None:
        self.target = rows

    def __enter__(self) -> None:
        self.prev = getattr(_TLS, "sink", None)
        _TLS.sink = self.target

    def __exit__(self, *exc: Any) -> None:
        _TLS.sink = self.prev
