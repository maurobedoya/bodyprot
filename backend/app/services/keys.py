"""Per-request SubQ API key.

The browser may send its own key in the ``X-SubQ-Key`` header (entered in the
app's Settings panel and kept in the browser only). It takes priority over
``SUBQ_API_KEY`` from .env. The key is never written to disk or logged.
"""

from __future__ import annotations

from contextvars import ContextVar

HEADER = "x-subq-key"

_request_key: ContextVar[str] = ContextVar("subq_request_key", default="")


def set_request_key(value: str) -> object:
    return _request_key.set(value.strip())


def reset_request_key(token: object) -> None:
    _request_key.reset(token)  # type: ignore[arg-type]


def request_key() -> str:
    return _request_key.get()


def resolve(env_key: str) -> tuple[str, str | None]:
    """Return (key, source) where source is 'browser', 'server' or None."""
    if k := request_key():
        return k, "browser"
    if env_key:
        return env_key, "server"
    return "", None
