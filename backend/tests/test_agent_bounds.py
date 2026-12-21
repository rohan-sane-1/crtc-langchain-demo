"""First-chunk watchdog, breaker expiry race, bounded history (fake models, no network)."""

import asyncio
import time

import pytest
from langchain.agents import create_agent
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGenerationChunk, ChatResult

from app.agent import breaker
from app.agent.breaker import CooldownFallbackMiddleware
from app.agent.history import STUB, bound_history


class StreamModel(BaseChatModel):
    model_name: str
    start_delay: float = 0.0  # time before the first chunk
    n_chunks: int = 1
    chunk_gap: float = 0.0

    @property
    def _llm_type(self) -> str:
        return "fake-stream"

    def _generate(self, messages, stop=None, run_manager=None, **kw) -> ChatResult:
        raise NotImplementedError

    async def _astream(self, messages, stop=None, run_manager=None, **kw):
        await asyncio.sleep(self.start_delay)
        for i in range(self.n_chunks):
            if i:
                await asyncio.sleep(self.chunk_gap)
            chunk = ChatGenerationChunk(message=AIMessageChunk(content=f"{self.model_name}{i} "))
            if run_manager:
                await run_manager.on_llm_new_token(chunk.text, chunk=chunk)
            yield chunk


@pytest.fixture(autouse=True)
def _clean():
    breaker.reset_cooldowns()
    yield
    breaker.reset_cooldowns()


async def run(primary, fallback, first_chunk_timeout_s=0.3):
    agent = create_agent(
        model=primary,
        middleware=[
            CooldownFallbackMiddleware(
                fallback, cooldown_s=60, first_chunk_timeout_s=first_chunk_timeout_s
            )
        ],
    )
    text = ""
    async for chunk, _meta in agent.astream(
        {"messages": [HumanMessage("hi")]}, stream_mode="messages"
    ):
        text += getattr(chunk, "text", "") or ""
    return text


async def test_slow_to_start_model_falls_over_at_first_chunk_timeout():
    a = StreamModel(model_name="a", start_delay=5)
    b = StreamModel(model_name="b")
    t = time.perf_counter()
    text = await run(a, b)
    elapsed = time.perf_counter() - t
    assert text.startswith("b0") and "a0" not in text
    assert 0.25 < elapsed < 2
    assert breaker.cooling_down("a")


async def test_long_stream_after_fast_start_is_not_cut():
    a = StreamModel(model_name="a", start_delay=0.02, n_chunks=8, chunk_gap=0.15)  # ~1.2 s > 0.3 s
    b = StreamModel(model_name="b")
    text = await run(a, b)
    assert text.count("a") == 8 and "b0" not in text
    assert not breaker.cooling_down("a")


def test_order_computes_cooldown_once_per_model(monkeypatch):
    a, b = StreamModel(model_name="a"), StreamModel(model_name="b")
    mw = CooldownFallbackMiddleware(b)
    calls: list[str] = []
    answers = iter([True, False])  # a flip between two reads must not drop a model

    def flaky(name):
        calls.append(name)
        return next(answers) if name == "a" else False

    monkeypatch.setattr(breaker, "cooling_down", flaky)

    class Req:
        model = a

    order = mw._order(Req())  # type: ignore[arg-type]
    assert calls.count("a") == 1
    assert sorted(breaker.model_name(m) for m in order) == ["a", "b"]


def test_real_google_model_copy_keeps_callbacks_working():
    from langchain_google_genai import ChatGoogleGenerativeAI

    m = ChatGoogleGenerativeAI(model="gemini-3.5-flash", api_key="k", timeout=60, max_retries=1)
    c = m.model_copy(update={"callbacks": [object()]})
    assert c.timeout == 60 and c.model == m.model and m.callbacks is None


def tool_turn(call_id: str, name: str, content: str):
    return [
        HumanMessage(f"q {call_id}"),
        AIMessage("", tool_calls=[{"id": call_id, "name": name, "args": {}}]),
        ToolMessage(content, tool_call_id=call_id, name=name),
        AIMessage(f"answer {call_id}"),
    ]


def test_old_tool_payloads_condensed_current_kept():
    msgs = [
        *tool_turn("old", "search_case_documents", "<source_text>BIG OLD</source_text>"),
        HumanMessage("q new"),
        AIMessage("", tool_calls=[{"id": "new", "name": "search_case_documents", "args": {}}]),
        ToolMessage("<source_text>CURRENT</source_text>", tool_call_id="new", name="x"),
    ]
    out = bound_history(msgs, {"search_case_documents"})
    tools = [m for m in out if isinstance(m, ToolMessage)]
    assert tools[0].content == STUB and tools[0].tool_call_id == "old"
    assert tools[1].content == "<source_text>CURRENT</source_text>"
    assert len(out) == len(msgs)
    assert "BIG OLD" in msgs[2].content  # input list not mutated (checkpoint keeps the record)


def test_calls_to_removed_tools_are_neutralized():
    msgs = [
        HumanMessage("q"),
        AIMessage("looking", tool_calls=[{"id": "1", "name": "ls", "args": {}}]),
        ToolMessage("files", tool_call_id="1", name="ls"),
        AIMessage("", tool_calls=[{"id": "2", "name": "write_todos", "args": {}}]),
        ToolMessage("ok", tool_call_id="2", name="write_todos"),
        HumanMessage("q2"),
    ]
    out = bound_history(msgs, {"search_case_documents"})
    assert not any(isinstance(m, ToolMessage) for m in out)
    assert all(not getattr(m, "tool_calls", None) for m in out)
    assert [m.text for m in out if m.type == "ai"] == ["looking"]
