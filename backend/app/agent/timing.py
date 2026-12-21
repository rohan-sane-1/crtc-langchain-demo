"""Per-turn timing: first token, total, and one record per LLM call (model, duration, tokens,
error class). Counts only; never stores prompt or answer text. Used by the chat route (one log
line per turn) and by scripts/latency_probe.py."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler


@dataclass
class LLMCall:
    started: float
    model: str = ""
    duration_s: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    error: str = ""


class _TimedQueue:
    """Forwards put_nowait to the real queue and notes when the first token event goes out."""

    def __init__(self, inner: Any, timer: TurnTimer) -> None:
        self._inner = inner
        self._timer = timer

    def put_nowait(self, item: Any) -> None:
        if isinstance(item, dict) and item.get("event") == "token":
            self._timer.mark_first_token()
        self._inner.put_nowait(item)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


class TurnTimer(BaseCallbackHandler):
    run_inline = True

    def __init__(self) -> None:
        self.t0 = time.perf_counter()
        self.first_token_s: float | None = None
        self.calls: list[LLMCall] = []
        self._open: dict[Any, LLMCall] = {}

    def wrap(self, queue: Any) -> _TimedQueue:
        return _TimedQueue(queue, self)

    def mark_first_token(self) -> None:
        if self.first_token_s is None:
            self.first_token_s = time.perf_counter() - self.t0

    # --- callbacks -------------------------------------------------------------------------
    def on_chat_model_start(self, serialized, messages, *, run_id, **kwargs) -> None:
        call = LLMCall(started=time.perf_counter())
        meta = kwargs.get("metadata") or {}
        call.model = str(meta.get("ls_model_name") or "")
        self._open[run_id] = call
        self.calls.append(call)

    def on_llm_end(self, response, *, run_id, **kwargs) -> None:
        call = self._open.pop(run_id, None)
        if call is None:
            return
        call.duration_s = time.perf_counter() - call.started
        try:
            msg = response.generations[0][0].message
            call.model = str(msg.response_metadata.get("model_name") or call.model).removeprefix(
                "models/"
            )
            u = msg.usage_metadata or {}
            call.input_tokens = int(u.get("input_tokens", 0))
            call.output_tokens = int(u.get("output_tokens", 0))
        except Exception:  # noqa: BLE001,S110 - timing must never break a turn
            pass

    def on_llm_error(self, error, *, run_id, **kwargs) -> None:
        call = self._open.pop(run_id, None)
        if call is None:
            return
        call.duration_s = time.perf_counter() - call.started
        call.error = type(error).__name__

    # --- summary ---------------------------------------------------------------------------
    def summary(self) -> dict[str, Any]:
        return {
            "total_s": round(time.perf_counter() - self.t0, 2),
            "first_token_s": None if self.first_token_s is None else round(self.first_token_s, 2),
            "llm_calls": len(self.calls),
            "llm_errors": sum(1 for c in self.calls if c.error),
            "models": sorted({c.model for c in self.calls if c.model and not c.error}),
            "input_tokens": sum(c.input_tokens for c in self.calls),
            "output_tokens": sum(c.output_tokens for c in self.calls),
        }

