"""Chat message route with a fake agent (no LLM, no network): SSE shape, persistence, guards."""

import asyncio
import json
import uuid
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient
from langchain_core.messages import AIMessage, AIMessageChunk
from sqlalchemy import select

from app.agent.retrieval import Hit
from app.db import get_session
from app.main import app
from app.models import Case, Chat, ChatMessage, User
from app.routes import messages as msg_routes

ORIGIN = {"Origin": "http://localhost:3000"}


class FakeAgent:
    """Registers one citation like the search tool would, then answers."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = []

    async def astream(self, payload, config=None, context=None, stream_mode=None):
        self.calls.append(payload["messages"][0]["content"])
        context.register(
            Hit(1, "d1", "Doc", "Rogers", "2026-01-01", 3, 4, 2, "https://x.crtc.gc.ca/a.pdf", "text")
        )
        call = {"name": "search_case_documents", "args": {}, "id": "t1"}
        yield "updates", {"model": {"messages": [AIMessage("", tool_calls=[call])]}}
        yield "messages", (AIMessageChunk(content="partial"), {"langgraph_node": "model"})

    async def aget_state(self, config):
        return SimpleNamespace(values={"messages": [AIMessage(self.answers.pop(0))]})


@pytest.fixture
async def env(db_session):
    from app.auth import current_user

    s = db_session
    async with s.maker().bind.begin() as conn:
        await conn.run_sync(
            lambda c: ChatMessage.metadata.create_all(c, tables=[ChatMessage.__table__])
        )
    alice = User(id=uuid.uuid4(), google_sub="a", email="a@example.com")
    bob = User(id=uuid.uuid4(), google_sub="b", email="b@example.com")
    case = Case(notice_number="2026-9", title="T")
    s.add_all([alice, bob, case])
    await s.commit()
    chat = Chat(user_id=alice.id, case_id=case.id)
    nocase = Chat(user_id=alice.id)
    s.add_all([chat, nocase])
    await s.commit()

    async def _session():
        async with s.maker() as sess:
            yield sess

    current = {"user": alice}
    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[current_user] = lambda: current["user"]
    msg_routes.chat_limiter.reset()
    app.state.agent = FakeAgent([])
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield SimpleNamespace(
            client=c, chat=chat, nocase=nocase, maker=s.maker, alice=alice, bob=bob, current=current
        )
    app.dependency_overrides.clear()
    del app.state.agent


def parse_sse(text: str):
    out = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        ev, data = None, None
        for line in block.split("\n"):
            if line.startswith("event:"):
                ev = line[6:].strip()
            elif line.startswith("data:"):
                data = json.loads(line[5:].strip())
        if ev:
            out.append((ev, data))
    return out


async def post(env, body, chat=None, headers=ORIGIN):
    return await env.client.post(f"/chats/{(chat or env.chat).id}/messages", json=body, headers=headers)


async def test_question_streams_validates_and_persists(env):
    app.state.agent = FakeAgent(["Main themes\n\nRates should fall [c1]."])
    r = await post(env, {"content": "themes?"})
    assert r.status_code == 200
    events = parse_sse(r.text)
    names = [e for e, _ in events]
    assert names[0] == "tool_start" and "token" in names and names[-1] == "final"
    final = events[-1][1]
    assert final["answer"]["citation_valid"] and final["answer"]["n_citations"] == 1
    assert final["answer"]["paragraphs"][1]["citations"][0]["url"] == "https://x.crtc.gc.ca/a.pdf"

    hist = (await env.client.get(f"/chats/{env.chat.id}/messages")).json()
    assert [m["role"] for m in hist] == ["user", "assistant"]
    assert hist[1]["structured"]["citation_valid"] is True


async def test_uncited_answer_gets_one_repair_pass(env):
    agent = FakeAgent(["Rates should fall.", "Rates should fall [c1]."])
    app.state.agent = agent
    final = parse_sse((await post(env, {"content": "q"})).text)[-1][1]
    assert len(agent.calls) == 2 and "failed citation validation" in agent.calls[1]
    assert final["answer"]["citation_valid"]


async def test_open_turn_is_not_stored_as_user_message_and_only_runs_once(env):
    app.state.agent = FakeAgent(["Knowledge base is up to date: 5 documents searchable."])
    assert parse_sse((await post(env, {"open": True})).text)[-1][0] == "final"
    again = await post(env, {"open": True})
    assert parse_sse(again.text) == [("skip", {"reason": "already opened"})]
    async with env.maker() as s:
        rows = list(await s.scalars(select(ChatMessage)))
    assert [m.role for m in rows] == ["assistant"]


async def test_guards(env):
    assert (await post(env, {"content": "x"}, chat=env.nocase)).status_code == 409
    assert (await post(env, {"content": "x" * 2001})).status_code == 422
    assert (await post(env, {})).status_code == 422
    assert (await post(env, {"content": "x"}, headers={})).status_code == 403  # no Origin
    env.current["user"] = env.bob  # another user's chat looks like a missing one
    assert (await post(env, {"content": "x"})).status_code == 404
    assert (await env.client.get(f"/chats/{env.chat.id}/messages")).status_code == 404


async def test_rate_limit(env, monkeypatch):
    monkeypatch.setattr(msg_routes, "chat_limiter", msg_routes.SlidingWindowLimiter(1, 600))
    app.state.agent = FakeAgent(["A [c1].", "B [c1]."])
    assert (await post(env, {"content": "1"})).status_code == 200
    again = await post(env, {"content": "2"})
    assert again.status_code == 429 and "retry-after" in again.headers


class HangingAgent(FakeAgent):
    """Starts a tool call, then never finishes until cancelled (a slow search)."""

    def __init__(self, answers):
        super().__init__(answers)
        self.started = asyncio.Event()
        self.hang = True

    async def astream(self, payload, config=None, context=None, stream_mode=None):
        if not self.hang:
            async for item in super().astream(payload, config, context, stream_mode):
                yield item
            return
        self.calls.append(payload["messages"][0]["content"])
        call = {"name": "search_case_documents", "args": {}, "id": "t1"}
        yield "updates", {"model": {"messages": [AIMessage("", tool_calls=[call])]}}
        self.started.set()
        await asyncio.sleep(3600)


async def cancel(env, chat=None):
    return await env.client.post(f"/chats/{(chat or env.chat).id}/turn/cancel", headers=ORIGIN)


async def test_cancel_mid_tool_call_then_next_turn_succeeds(env):
    agent = HangingAgent(["Fine [c1]."])
    app.state.agent = agent
    turn = asyncio.create_task(post(env, {"content": "slow one"}))
    await asyncio.wait_for(agent.started.wait(), 5)
    assert env.chat.id in msg_routes._active

    r = await cancel(env)
    assert r.status_code == 202
    events = parse_sse((await asyncio.wait_for(turn, 5)).text)
    assert [e for e, _ in events][-1] == "stopped"
    stopped = events[-1][1]
    assert stopped["answer"]["paragraphs"][0]["text"] == "Stopped."
    assert env.chat.id not in msg_routes._active

    hist = (await env.client.get(f"/chats/{env.chat.id}/messages")).json()
    assert [(m["role"], m["content"]) for m in hist] == [("user", "slow one"), ("assistant", "Stopped.")]
    assert hist[1]["run_id"] is None

    agent.hang = False
    nxt = await post(env, {"content": "again"})
    assert nxt.status_code == 200 and parse_sse(nxt.text)[-1][0] == "final"


async def test_cancel_is_owner_checked(env):
    agent = HangingAgent([])
    app.state.agent = agent
    turn = asyncio.create_task(post(env, {"content": "slow"}))
    await asyncio.wait_for(agent.started.wait(), 5)
    env.current["user"] = env.bob
    assert (await cancel(env)).status_code == 404
    assert env.chat.id in msg_routes._active  # untouched
    env.current["user"] = env.alice
    assert (await cancel(env)).status_code == 202
    await asyncio.wait_for(turn, 5)


async def test_cancel_with_nothing_running_is_204(env):
    r = await cancel(env)
    assert r.status_code == 204
    assert (await cancel(env)).status_code == 204  # idempotent


async def test_busy_409_does_not_use_a_rate_limit_slot(env, monkeypatch):
    monkeypatch.setattr(msg_routes, "chat_limiter", msg_routes.SlidingWindowLimiter(2, 600))
    agent = HangingAgent(["ok [c1]."])
    app.state.agent = agent
    turn = asyncio.create_task(post(env, {"content": "slow"}))  # slot 1
    await asyncio.wait_for(agent.started.wait(), 5)
    for _ in range(3):
        assert (await post(env, {"content": "queued"})).status_code == 409
    assert (await cancel(env)).status_code == 202
    await asyncio.wait_for(turn, 5)
    agent.hang = False
    assert (await post(env, {"content": "next"})).status_code == 200  # slot 2, still allowed


async def _rows(env):
    async with env.maker() as s:
        rows = await s.scalars(select(ChatMessage).where(ChatMessage.role == "assistant"))
        return [m.content for m in rows]


def _slow_save(monkeypatch, delay=0.4):
    entered = asyncio.Event()
    orig = msg_routes._save_answer

    async def slow(*a, **k):
        entered.set()
        await asyncio.sleep(delay)
        return await orig(*a, **k)

    monkeypatch.setattr(msg_routes, "_save_answer", slow)
    return entered


async def test_stream_closes_before_langsmith_feedback(env, monkeypatch):
    import time

    s = msg_routes.get_settings()
    monkeypatch.setattr(s, "langsmith_tracing", True)
    monkeypatch.setattr(s, "langsmith_api_key", "k")
    finished = []

    def slow_feedback(run_id, structured):
        time.sleep(0.8)
        finished.append(run_id)

    monkeypatch.setattr(msg_routes, "_auto_feedback", slow_feedback)
    app.state.agent = FakeAgent(["Fine [c1]."])
    t0 = asyncio.get_running_loop().time()
    r = await post(env, {"content": "q"})
    elapsed = asyncio.get_running_loop().time() - t0
    assert parse_sse(r.text)[-1][0] == "final"
    assert elapsed < 0.6 and not finished  # stream ended while feedback still running
    assert env.chat.id not in msg_routes._active
    await asyncio.wait_for(asyncio.gather(*list(msg_routes._tasks)), 5)
    assert len(finished) == 1  # it still ran, in the background


async def test_concurrent_posts_run_exactly_one_turn(env):
    agent = HangingAgent(["x [c1]."])
    app.state.agent = agent
    t1 = asyncio.create_task(post(env, {"content": "a"}))
    t2 = asyncio.create_task(post(env, {"content": "b"}))
    await asyncio.wait_for(agent.started.wait(), 5)
    done, _ = await asyncio.wait({t1, t2}, timeout=5, return_when=asyncio.FIRST_COMPLETED)
    assert [t.result().status_code for t in done] == [409]  # the loser, before any answer
    assert (await cancel(env)).status_code == 202
    await asyncio.wait_for(asyncio.gather(t1, t2), 5)
    assert sorted(t.result().status_code for t in (t1, t2)) == [200, 409]
    assert len(agent.calls) == 1
    assert env.chat.id not in msg_routes._active


async def test_rejected_post_releases_its_slot(env, monkeypatch):
    monkeypatch.setattr(msg_routes, "chat_limiter", msg_routes.SlidingWindowLimiter(1, 600))
    app.state.agent = FakeAgent(["A [c1]."])
    assert (await post(env, {"content": "1"})).status_code == 200
    assert (await post(env, {"content": "2"})).status_code == 429
    assert env.chat.id not in msg_routes._active


async def test_stop_during_answer_save_keeps_the_answer_only(env, monkeypatch):
    entered = _slow_save(monkeypatch)
    app.state.agent = FakeAgent(["Fine [c1]."])
    turn = asyncio.create_task(post(env, {"content": "q"}))
    await asyncio.wait_for(entered.wait(), 5)
    # Stop through the API: the turn is past the agent phase, so it is not cancelled.
    assert (await cancel(env)).status_code == 202
    events = parse_sse((await asyncio.wait_for(turn, 5)).text)
    assert events[-1][0] == "final"
    assert await _rows(env) == ["Fine [c1]."]


async def test_hard_cancel_during_answer_save_does_not_add_stopped(env, monkeypatch):
    entered = _slow_save(monkeypatch)
    app.state.agent = FakeAgent(["Fine [c1]."])
    turn = asyncio.create_task(post(env, {"content": "q"}))
    await asyncio.wait_for(entered.wait(), 5)
    msg_routes._active[env.chat.id].task.cancel()  # e.g. shutdown, bypassing the API
    events = parse_sse((await asyncio.wait_for(turn, 5)).text)
    assert events[-1][0] == "final"
    assert await _rows(env) == ["Fine [c1]."]


async def test_second_cancel_during_stopped_save_still_saves_it(env, monkeypatch):
    agent = HangingAgent([])
    app.state.agent = agent
    entered = _slow_save(monkeypatch)
    turn = asyncio.create_task(post(env, {"content": "slow"}))
    await asyncio.wait_for(agent.started.wait(), 5)
    first = asyncio.create_task(cancel(env))
    await asyncio.wait_for(entered.wait(), 5)  # now saving "Stopped."
    task = msg_routes._active[env.chat.id].task
    task.cancel()  # second, raw cancel
    again = await asyncio.wait_for(cancel(env), 1)  # API: already stopping -> immediate 202
    assert again.status_code == 202
    events = parse_sse((await asyncio.wait_for(turn, 5)).text)
    assert events[-1][0] == "stopped" and events[-1][1]["message_id"]
    assert (await first).status_code == 202
    assert await _rows(env) == ["Stopped."]


async def test_cancel_releases_db_session_before_waiting(env, monkeypatch):
    agent = HangingAgent([])
    app.state.agent = agent
    closed = []
    orig_close = msg_routes.AsyncSession.close

    async def spy(self):
        t = msg_routes._active.get(env.chat.id)
        if t is not None and t.task is not None:
            closed.append(t.state)
        return await orig_close(self)

    monkeypatch.setattr(msg_routes.AsyncSession, "close", spy)
    turn = asyncio.create_task(post(env, {"content": "slow"}))
    await asyncio.wait_for(agent.started.wait(), 5)
    assert (await cancel(env)).status_code == 202
    await asyncio.wait_for(turn, 5)
    assert "running" in closed  # closed before the turn was told to stop


class SlowAgent(FakeAgent):
    async def astream(self, payload, config=None, context=None, stream_mode=None):
        yield "messages", (AIMessageChunk(content="partial"), {"langgraph_node": "model"})
        await asyncio.sleep(3600)


async def test_turn_deadline_saves_message_and_emits_error(env, monkeypatch):
    monkeypatch.setattr(msg_routes.get_settings(), "chat_turn_deadline_s", 0.3)
    app.state.agent = SlowAgent([])
    r = await asyncio.wait_for(post(env, {"content": "q"}), 5)
    events = parse_sse(r.text)
    assert events[-1][0] == "error"
    assert events[-1][1]["message"] == "This answer took too long and was stopped. Try again."
    assert await _rows(env) == ["This answer took too long and was stopped. Try again."]
    assert env.chat.id not in msg_routes._active
