"""Model fallback with a cooldown ("circuit breaker").

langchain's ModelFallbackMiddleware always tries the primary model first, so while the primary
is overloaded every model call pays its full failure time before the fallback runs. This
middleware remembers which models just failed with an availability error (503, 429, timeout) and
puts them at the back of the queue for ``cooldown_s`` seconds, so the next call goes straight to
a healthy model.

The cooldown is module-level (shared by every chat in this process) and only touched from the
event loop / a single thread at a time with no awaits between read and write, so it needs no lock.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain.agents.middleware.model_fallback import _sanitize_request_for_fallback
from langchain.agents.middleware.types import ModelRequest, ModelResponse
from langchain_core.callbacks import AsyncCallbackHandler
from langgraph.errors import GraphBubbleUp

log = logging.getLogger(__name__)

_cooldown: dict[str, float] = {}  # model name -> time.monotonic() until which it is skipped


def _now() -> float:
    return time.monotonic()


def reset_cooldowns() -> None:
    _cooldown.clear()


def cooling_down(name: str) -> bool:
    until = _cooldown.get(name)
    if until is None:
        return False
    if until <= _now():
        _cooldown.pop(name, None)
        return False
    return True


def model_name(model: Any) -> str:
    for attr in ("model_name", "model"):
        v = getattr(model, attr, None)
        if isinstance(v, str) and v:
            return v.removeprefix("models/")
    return type(model).__name__


def _chain(exc: BaseException):
    seen = 0
    while exc is not None and seen < 6:
        yield exc
        exc = exc.__cause__ or exc.__context__  # type: ignore[assignment]
        seen += 1


def is_availability_error(exc: BaseException) -> bool:
    """503 / 429 / timeout, however the SDK wrapped it. Anything else (400, auth, a bug) is not a
    reason to park a model."""
    for e in _chain(exc):
        if isinstance(e, (TimeoutError, asyncio.TimeoutError)):
            return True
        for attr in ("code", "status_code", "status"):
            v = getattr(e, attr, None)
            if v in (429, 503):
                return True
        resp = getattr(e, "response", None)
        if getattr(resp, "status_code", None) in (429, 503):
            return True
        if "timeout" in type(e).__name__.lower():
            return True
        text = str(e).lower()
        if any(
            k in text
            for k in ("503", "429", "unavailable", "resource_exhausted", "timed out", "high demand")
        ):
            return True
    return False


class _FirstChunk(AsyncCallbackHandler):
    """Sets an event when the model emits its first streamed token/chunk."""

    def __init__(self) -> None:
        self.seen = asyncio.Event()

    async def on_llm_new_token(self, token: str, **kwargs: Any) -> None:
        self.seen.set()


class CooldownFallbackMiddleware(AgentMiddleware):
    """Primary = ``request.model``; ``fallbacks`` follow in order. Healthy models are tried
    first (in that order), models on cooldown last.

    ``first_chunk_timeout_s`` is a time-to-first-chunk watchdog (async path only): if a model
    emits nothing within that time the attempt is aborted and the next model is tried. Once a
    chunk has arrived the attempt is never cut, so long streamed answers are unaffected (the
    per-request SDK timeout is generous and is only a last-resort cap). It relies on the call
    streaming (the app uses ``astream``; a non-streaming call emits no chunks and is capped at
    this value). 0 disables it."""

    def __init__(
        self, *fallbacks: Any, cooldown_s: float = 180.0, first_chunk_timeout_s: float = 0.0
    ) -> None:
        super().__init__()
        self.models = list(fallbacks)
        self.cooldown_s = cooldown_s
        self.first_chunk_timeout_s = first_chunk_timeout_s

    def _order(self, request: ModelRequest) -> list[Any]:
        # One cooling_down() call per model: two calls could straddle an expiry and drop it.
        flags = [(m, cooling_down(model_name(m))) for m in [request.model, *self.models]]
        return [m for m, c in flags if not c] + [m for m, c in flags if c]

    async def _attempt(self, request: ModelRequest, model: Any, handler) -> Any:
        req = self._req(request, model)
        timeout = self.first_chunk_timeout_s
        cbs = getattr(req.model, "callbacks", None)
        if timeout <= 0 or not (cbs is None or isinstance(cbs, list)):
            return await handler(req)
        watch = _FirstChunk()
        req = req.override(model=req.model.model_copy(update={"callbacks": [*(cbs or []), watch]}))
        task = asyncio.ensure_future(handler(req))
        waiter = asyncio.ensure_future(watch.seen.wait())
        try:
            await asyncio.wait({task, waiter}, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
            if not task.done() and not watch.seen.is_set():
                raise TimeoutError(f"{model_name(model)}: no output within {timeout:g}s")
            return await task
        finally:
            waiter.cancel()
            if not task.done():
                task.cancel()
                with contextlib.suppress(BaseException):
                    await task

    def _failed(self, model: Any, exc: Exception) -> None:
        name = model_name(model)
        if self.cooldown_s > 0 and is_availability_error(exc):
            _cooldown[name] = _now() + self.cooldown_s
            log.warning(
                "model %s on cooldown for %ss (%s)", name, self.cooldown_s, type(exc).__name__
            )

    def _req(self, request: ModelRequest, model: Any) -> ModelRequest:
        if model is request.model:
            return request
        return _sanitize_request_for_fallback(request, model).override(model=model)

    async def awrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], Awaitable[ModelResponse]],
    ):
        last: Exception | None = None
        for model in self._order(request):
            try:
                return await self._attempt(request, model, handler)
            except GraphBubbleUp:
                raise
            except Exception as e:  # noqa: BLE001 - any model failure triggers failover
                last = e
                self._failed(model, e)
        assert last is not None
        raise last

    def wrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], ModelResponse],
    ):
        last: Exception | None = None
        for model in self._order(request):
            try:
                return handler(self._req(request, model))
            except GraphBubbleUp:
                raise
            except Exception as e:  # noqa: BLE001 - any model failure triggers failover
                last = e
                self._failed(model, e)
        assert last is not None
        raise last
