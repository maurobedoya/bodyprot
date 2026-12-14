from __future__ import annotations

import json
import re
import logging
import random
import threading
import time
import zlib
from collections.abc import Iterator
from typing import Any

from openai import APIConnectionError, APIStatusError, APITimeoutError, OpenAI, RateLimitError

from app.config import Settings, get_settings
from app.services import keys, usage

logger = logging.getLogger(__name__)


class Cancelled(Exception):
    """The user cancelled a running Savant request."""


def _is_concurrency_limit(exc: Exception) -> bool:
    return "concurrent input tokens" in str(exc).lower()


class _InflightGate:
    """Keeps the input tokens SubQ is still taking in (prompt not yet processed) under the account's limit.
    A request holds its share from the moment it is sent until Savant streams its first token (the prompt
    is processed by then; a cached 3.7M-token prompt takes well under a second, an uncached one ~1 min).
    A request bigger than the limit on its own still goes, alone."""

    HOLD_MAX = 240.0  # seconds; never hold a share longer than this, even if no token arrives

    def __init__(self) -> None:
        self.cv = threading.Condition()
        self.used = 0

    def acquire(self, n: int, limit: int, cancel: threading.Event | None = None) -> None:
        with self.cv:
            while self.used > 0 and self.used + n > limit:
                if cancel is not None and cancel.is_set():
                    raise Cancelled()
                self.cv.wait(0.5)
            self.used += n

    def release(self, n: int) -> None:
        with self.cv:
            self.used = max(0, self.used - n)
            self.cv.notify_all()


GATE = _InflightGate()


def prompt_tokens(messages: list[dict[str, Any]]) -> int:
    """A quick estimate of a prompt's tokens (~3.6 characters per token on papers)."""
    return int(sum(len(str(m.get("content") or "")) for m in messages) / 3.6) + 50


class SubQClient:
    """OpenAI-compatible client pointed at SubQ Savant."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.api_key, self.key_source = keys.resolve(self.settings.subq_api_key)
        if not self.api_key:
            self.client = None
        else:
            self.client = OpenAI(
                api_key=self.api_key,
                base_url=self.settings.subq_base_url,
                timeout=1200.0,
            )

    @property
    def available(self) -> bool:
        return bool(self.api_key and self.client)

    def _retry(self, fn, *, attempts: int = 6):
        delay = 2.0
        last_exc: Exception | None = None
        attempt = 0
        busy_since: float | None = None
        while attempt < attempts:
            try:
                return fn()
            except (RateLimitError, APIConnectionError, APITimeoutError) as exc:
                last_exc = exc
            except APIStatusError as exc:
                last_exc = exc
                code = None
                try:
                    code = (exc.body or {}).get("error", {}).get("code")  # type: ignore[union-attr]
                except Exception:
                    code = None
                if exc.status_code != 429 and code not in {
                    "rate_limit_exceeded",
                    "model_rejected_request",
                }:
                    raise
            if last_exc is not None and _is_concurrency_limit(last_exc):
                # another request (maybe from another program) is still taking in its prompt: wait for it,
                # for up to 30 minutes, without using up the normal retries
                busy_since = busy_since or time.time()
                if time.time() - busy_since < 1800:
                    logger.warning("SubQ concurrent input token limit; waiting to retry")
                    time.sleep(20 + random.uniform(0, 10))
                    continue
            attempt += 1
            jitter = random.uniform(0, delay * 0.25)
            sleep_for = delay + jitter
            logger.warning(
                "SubQ rate/busy limit; retry %s/%s in %.1fs",
                attempt,
                attempts,
                sleep_for,
            )
            time.sleep(sleep_for)
            delay = min(delay * 2, 60.0)
        assert last_exc is not None
        raise last_exc

    def chat_completion(
        self,
        messages: list[dict[str, Any]],
        *,
        reasoning_effort: str = "high",
        response_format: dict[str, Any] | None = None,
        prompt_cache_key: str | None = None,
        max_tokens: int | None = 32000,
        stream: bool = False,
        kind: str = "chat",
    ) -> Any:
        if not self.client:
            raise RuntimeError("No SubQ API key: add one in Settings or set SUBQ_API_KEY")

        kwargs: dict[str, Any] = {
            "model": self.settings.subq_model,
            "messages": messages,
            "reasoning_effort": reasoning_effort,
            "temperature": 1,
            "stream": stream,
        }
        if max_tokens is not None:
            kwargs["max_tokens"] = max_tokens
        if response_format is not None:
            kwargs["response_format"] = response_format
        if prompt_cache_key:
            kwargs["prompt_cache_key"] = prompt_cache_key

        if stream:
            kwargs["stream_options"] = {"include_usage": True}

        def _call():
            return self.client.chat.completions.create(**kwargs)

        started = time.time()
        result = self._retry(_call)
        if not stream:
            try:
                usage.record(kind, self.settings.subq_model, getattr(result, "usage", None),
                             seconds=time.time() - started, key_source=self.key_source)
            except Exception:  # never fail a request because of bookkeeping
                logger.exception("could not record usage")
        return result

    def structured_json(
        self,
        messages: list[dict[str, Any]],
        schema: dict[str, Any],
        *,
        schema_name: str = "extraction",
        reasoning_effort: str = "high",
        prompt_cache_key: str | None = None,
        max_tokens: int | None = 32000,
        on_progress: Any = None,
        cancel: threading.Event | None = None,
        on_start: Any = None,
    ) -> dict[str, Any]:
        """`on_progress(dict)`, if given, is called about twice a second while the answer streams
        with the characters received so far (reasoning and JSON), for progress UIs.
        `cancel`, if given and set, closes the stream at once (the HTTP request to SubQ is dropped)
        and raises Cancelled."""
        response_format = {
            "type": "json_schema",
            "json_schema": {
                "name": schema_name,
                "strict": True,
                "schema": schema,
            },
        }
        # Stream even though we only need the final JSON: a silent multi-minute request over a
        # multi-million-token corpus gets cut by the network (~340 s seen), while a stream keeps
        # bytes flowing until Savant finishes reasoning.
        share = prompt_tokens(messages)
        GATE.acquire(share, self.settings.subq_inflight_tokens, cancel)
        held = [True]

        def let_go() -> None:
            if held[0]:
                held[0] = False
                GATE.release(share)

        try:
            if on_start:
                on_start()
            stream = self.chat_completion(
                messages,
                reasoning_effort=reasoning_effort,
                response_format=response_format,
                prompt_cache_key=prompt_cache_key,
                max_tokens=max_tokens,
                stream=True,
                kind=schema_name,
            )
        except BaseException:
            let_go()
            raise
        threading.Timer(GATE.HOLD_MAX, let_go).start()
        started = time.time()
        finished = threading.Event()
        if cancel is not None:
            if cancel.is_set():
                stream.close()
                raise Cancelled()

            def _watch() -> None:  # reasoning can be silent for minutes: close from outside the loop
                while not finished.is_set():
                    if cancel.wait(0.3):
                        try:
                            stream.close()
                        except Exception:
                            pass
                        return

            threading.Thread(target=_watch, daemon=True).start()
        parts: list[str] = []
        finish_reason = None
        out_chars = 0
        reasoning_chars = 0
        last_report = 0.0
        try:
            for event in self._iter_events(stream, cancel):
                if getattr(event, "usage", None):
                    try:
                        usage.record(schema_name, self.settings.subq_model, event.usage,
                                     seconds=time.time() - started, key_source=self.key_source)
                    except Exception:  # never fail a request because of bookkeeping
                        logger.exception("could not record usage")
                if held[0] and event.choices:  # Savant is answering: its prompt is processed
                    let_go()
                for choice in event.choices or []:
                    if choice.delta and choice.delta.content:
                        parts.append(choice.delta.content)
                        out_chars += len(choice.delta.content)
                    if choice.delta is not None:
                        # SubQ streams its reasoning in a non-OpenAI field; name varies by SDK version
                        extra = getattr(choice.delta, "model_extra", None) or {}
                        r = getattr(choice.delta, "reasoning", None) or extra.get("reasoning") or extra.get("reasoning_content")
                        if isinstance(r, str):
                            reasoning_chars += len(r)
                    if choice.finish_reason:
                        finish_reason = choice.finish_reason
                if time.time() - last_report > 0.5:
                    last_report = time.time()
                    if on_progress:
                        try:
                            on_progress({"output_chars": out_chars, "reasoning_chars": reasoning_chars})
                        except Exception:
                            logger.exception("progress callback failed")
                    if out_chars > 12_000 and _looping(parts):
                        # the model is repeating itself: stop paying for it and keep what is complete
                        logger.warning("Savant output is looping after %d chars; closing the stream", out_chars)
                        finish_reason = "repetition"
                        try:
                            stream.close()
                        except Exception:
                            pass
                        break
        finally:
            finished.set()
            let_go()
        content = "".join(parts) or "{}"
        try:
            return json.loads(content)
        except json.JSONDecodeError as exc:
            salvaged = salvage_json(content)
            if salvaged is not None:
                logger.warning("Savant output was cut (finish_reason=%s); kept %d complete findings",
                               finish_reason, len(salvaged.get("findings", [])))
                salvaged["_truncated"] = finish_reason or "incomplete"
                return salvaged
            raise RuntimeError(
                f"Savant returned incomplete JSON (finish_reason={finish_reason}); "
                "if it is 'length', raise max_tokens"
            ) from exc

    @staticmethod
    def _iter_events(stream: Any, cancel: threading.Event | None):
        try:
            for event in stream:
                if cancel is not None and cancel.is_set():
                    raise Cancelled()
                yield event
        except Cancelled:
            raise
        except Exception:
            if cancel is not None and cancel.is_set():
                raise Cancelled() from None
            raise
        if cancel is not None and cancel.is_set():
            raise Cancelled()

    def warm_cache(self, messages: list[dict[str, Any]], *, prompt_cache_key: str, cancel: threading.Event | None = None) -> dict[str, Any]:
        """Send a prompt once with a tiny answer so SubQ caches its prefix: later requests that start with the
        same text (the corpus) are then billed at the cached input rate. Returns the usage counts."""
        share = prompt_tokens(messages)
        GATE.acquire(share, self.settings.subq_inflight_tokens, cancel)
        try:
            stream = self.chat_completion(
                messages, reasoning_effort="low", prompt_cache_key=prompt_cache_key, max_tokens=64, stream=True, kind="cache_warmup",
            )
        except BaseException:
            GATE.release(share)
            raise
        started = time.time()
        counts: dict[str, Any] = {}
        try:
            events = list(self._iter_events(stream, cancel))
        finally:
            GATE.release(share)
        for event in events:
            if getattr(event, "usage", None):
                try:
                    row = usage.record("bodyprot_cache_warmup", self.settings.subq_model, event.usage,
                                       seconds=time.time() - started, key_source=self.key_source)
                    counts = dict(row)
                except Exception:
                    logger.exception("could not record usage")
        counts["seconds"] = round(time.time() - started, 1)
        return counts

    def stream_text(
        self,
        messages: list[dict[str, Any]],
        *,
        reasoning_effort: str = "low",
        prompt_cache_key: str | None = None,
        max_tokens: int | None = 8000,
    ) -> Iterator[str]:
        stream = self.chat_completion(
            messages,
            reasoning_effort=reasoning_effort,
            prompt_cache_key=prompt_cache_key,
            max_tokens=max_tokens,
            stream=True,
        )
        started = time.time()
        for event in stream:
            if getattr(event, "usage", None):
                usage.record("chat-stream", self.settings.subq_model, event.usage,
                             seconds=time.time() - started, key_source=self.key_source)
            if not event.choices:
                continue
            delta = event.choices[0].delta
            if delta and delta.content:
                yield delta.content


def _looping(parts: list[str], window: int = 6000) -> bool:
    """True when the last few thousand characters are one short passage repeated over and over
    (a degenerate answer). Normal JSON findings compress to ~30%; a loop to a few percent."""
    tail: list[str] = []
    n = 0
    for p in reversed(parts):
        tail.append(p)
        n += len(p)
        if n >= window:
            break
    text = "".join(reversed(tail))[-window:]
    if len(text) < window:
        return False
    return len(zlib.compress(text.encode("utf-8", "ignore"), 6)) / len(text) < 0.07


def salvage_json(content: str) -> dict[str, Any] | None:
    """Keep the complete findings/properties of a JSON answer that was cut off (finish_reason=length).

    The extraction schema writes {"findings": [...], "properties": [...], "reconciliation": {...}};
    every array item that closed before the cut is kept. None if nothing could be read."""
    dec = json.JSONDecoder()
    out: dict[str, Any] = {}
    for key in ("findings", "properties"):
        m = re.search(r'"%s"\s*:\s*\[' % key, content)
        if not m:
            continue
        items, i = [], m.end()
        while True:
            while i < len(content) and content[i] in " \t\r\n,":
                i += 1
            if i >= len(content) or content[i] == "]":
                break
            try:
                obj, i = dec.raw_decode(content, i)
            except json.JSONDecodeError:
                break
            items.append(obj)
        out[key] = items
    if not out.get("findings"):
        return None
    out.setdefault("properties", [])
    out["reconciliation"] = {"consensus": [], "contradictions": [], "gaps": []}
    return out
