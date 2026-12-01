"""Cooldown fallback middleware + build_agent model settings, with fake chat models (no network)."""

import asyncio
import time
from typing import Any

import pytest
from langchain.agents import create_agent
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from app.agent import breaker
from app.agent.breaker import CooldownFallbackMiddleware, is_availability_error


class Err503(Exception):
    code = 503


class Err400(Exception):
    code = 400


class FakeModel(BaseChatModel):
    model_name: str
    mode: str = "ok"  # ok | 503 | 429 | 400 | hang
    calls: int = 0

    @property
    def _llm_type(self) -> str:
        return "fake"

    def _generate(self, messages, stop=None, run_manager=None, **kw) -> ChatResult:
        raise NotImplementedError

    async def _agenerate(self, messages, stop=None, run_manager=None, **kw) -> ChatResult:
        self.calls += 1
        if self.mode == "503":
            raise Err503("UNAVAILABLE high demand")
        if self.mode == "429":
            e = Exception("RESOURCE_EXHAUSTED")
            e.code = 429  # type: ignore[attr-defined]
            raise e
        if self.mode == "400":
            raise Err400("bad request")
        if self.mode == "hang":
            await asyncio.sleep(30)
        return ChatResult(generations=[ChatGeneration(message=AIMessage(f"from {self.model_name}"))])


@pytest.fixture(autouse=True)
def _clean():
    breaker.reset_cooldowns()
    yield
    breaker.reset_cooldowns()


def make(primary: FakeModel, *fallbacks: FakeModel, cooldown_s: float = 180.0):
    return create_agent(
        model=primary, middleware=[CooldownFallbackMiddleware(*fallbacks, cooldown_s=cooldown_s)]
    )


async def ask(agent) -> str:
    out = await agent.ainvoke({"messages": [HumanMessage("hi")]})
    return out["messages"][-1].text


async def test_503_reaches_fallback_fast():
    a, b = FakeModel(model_name="a", mode="503"), FakeModel(model_name="b")
    t = time.perf_counter()
    assert await ask(make(a, b)) == "from b"
    assert time.perf_counter() - t < 0.1
    assert a.calls == 1 and b.calls == 1


async def test_next_call_skips_primary_during_cooldown():
    a, b = FakeModel(model_name="a", mode="503"), FakeModel(model_name="b")
    agent = make(a, b)
    await ask(agent)
    assert await ask(agent) == "from b"
    assert a.calls == 1  # not retried while cooling down
    assert b.calls == 2


async def test_cooldown_expiry_restores_order(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(breaker, "_now", lambda: clock[0])
    a, b = FakeModel(model_name="a", mode="429"), FakeModel(model_name="b")
    agent = make(a, b, cooldown_s=60)
    await ask(agent)
    assert breaker.cooling_down("a")
    clock[0] += 61
    a.mode = "ok"
    assert await ask(agent) == "from a"
    assert not breaker.cooling_down("a")


async def test_all_cooling_down_tries_normal_order():
    a, b = FakeModel(model_name="a", mode="503"), FakeModel(model_name="b", mode="503")
    agent = make(a, b)
    with pytest.raises(Err503):
        await ask(agent)
    assert breaker.cooling_down("a") and breaker.cooling_down("b")
    a.mode = "ok"
    assert await ask(agent) == "from a"  # normal order, primary first


async def test_non_availability_error_falls_through_without_cooldown():
    a, b = FakeModel(model_name="a", mode="400"), FakeModel(model_name="b")
    assert await ask(make(a, b)) == "from b"
    assert not breaker.cooling_down("a")


async def test_timeout_error_puts_model_on_cooldown():
    a, b = FakeModel(model_name="a", mode="hang"), FakeModel(model_name="b")
    agent = make(a, b)
    # Model-level timeout is enforced by the SDK; emulate by cancelling the hang with wait_for
    # inside a wrapper that raises TimeoutError, which is what the SDK surfaces.
    orig = a._agenerate

    async def short(*args, **kw):
        await asyncio.wait_for(orig(*args, **kw), timeout=0.05)

    object.__setattr__(a, "_agenerate", short)
    t = time.perf_counter()
    assert await ask(agent) == "from b"
    assert time.perf_counter() - t < 1
    assert breaker.cooling_down("a")


def test_is_availability_error():
    assert is_availability_error(Err503("x"))
    assert is_availability_error(TimeoutError())
    assert is_availability_error(RuntimeError("wrapped")) is False
    try:
        try:
            raise Err503("inner")
        except Err503 as e:
            raise RuntimeError("outer") from e
    except RuntimeError as outer:
        assert is_availability_error(outer)
    assert not is_availability_error(Err400("nope"))


def test_build_agent_passes_model_settings(monkeypatch):
    from app.agent import build
    from app.config import get_settings

    seen: list[dict[str, Any]] = []

    class Rec:
        def __init__(self, **kw):
            seen.append(kw)
            self.model_name = kw["model"]

    captured = {}
    monkeypatch.setattr(build, "ChatGoogleGenerativeAI", Rec)
    monkeypatch.setattr(build, "create_agent", lambda **kw: captured.update(kw) or "agent")
    s = get_settings().model_copy(
        update={
            "llm_model": "m1",
            "llm_fallback_models": "m2",
            "google_api_key": "k",
            "llm_timeout_s": 7.0,
            "llm_fallback_timeout_s": 9.0,
            "llm_thinking_level": "low",
            "llm_max_output_tokens": 800,
            "llm_breaker_s": 33.0,
        }
    )
    assert build.build_agent(s, None) == "agent"
    by_model = {k["model"]: k for k in seen}
    assert by_model["m1"]["timeout"] == 7.0 and by_model["m2"]["timeout"] == 9.0
    for kw in by_model.values():
        assert kw["max_retries"] == 1
        assert kw["thinking_level"] == "low"
        assert kw["max_output_tokens"] == 800
    mw = captured["middleware"][0]
    assert isinstance(mw, CooldownFallbackMiddleware) and mw.cooldown_s == 33.0
    assert any(type(m).__name__ == "PatchToolCallsMiddleware" for m in captured["middleware"])

    seen.clear()
    build.build_agent(s.model_copy(update={"llm_thinking_level": ""}), None)
    assert all("thinking_level" not in kw for kw in seen)


def test_real_constructor_accepts_params():
    from langchain_google_genai import ChatGoogleGenerativeAI

    m = ChatGoogleGenerativeAI(
        model="gemini-3.5-flash", api_key="k", timeout=12, max_retries=1,
        thinking_level="low", max_output_tokens=1200,
    )
    assert m.timeout == 12 and m.max_retries == 1 and m.max_output_tokens == 1200
    assert m.thinking_level == "low"
