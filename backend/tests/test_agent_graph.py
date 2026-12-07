"""M4: create_agent graph shape, streaming from the "model" node, resume of old deep-agent
threads, and repair of interrupted tool calls. Fake models only (no network)."""

import uuid

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langgraph.checkpoint.memory import InMemorySaver

from app.agent import build
from app.agent.context import CaseContext
from app.config import get_settings

TOOLS = {"check_kb_status", "refresh_knowledge_base", "search_case_documents", "get_paragraphs"}


class Scripted(BaseChatModel):
    model_name: str = "scripted"
    replies: list = []  # noqa: RUF012
    seen: list = []  # noqa: RUF012

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools, **kw):
        return self

    def _next(self, messages) -> AIMessage:
        self.seen.append(list(messages))
        return self.replies.pop(0)

    def _generate(self, messages, stop=None, run_manager=None, **kw) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=self._next(messages))])

    def _stream(self, messages, stop=None, run_manager=None, **kw):
        m = self._next(messages)
        yield ChatGenerationChunk(message=AIMessageChunk(content=m.content, tool_calls=[]))


def _agent(model, saver=None):
    from langchain.agents import create_agent

    from app.agent.patch_tool_calls import PatchToolCallsMiddleware
    from app.agent.prompts import SYSTEM_PROMPT

    return create_agent(
        model=model, tools=[], system_prompt=SYSTEM_PROMPT, context_schema=CaseContext,
        checkpointer=saver or InMemorySaver(), middleware=[PatchToolCallsMiddleware()],
        name="crtc_copilot",
    )


def _ctx():
    return CaseContext(user_id=uuid.uuid4(), chat_id=uuid.uuid4(), case_id=uuid.uuid4(), notice_number="x")


def test_build_agent_has_exactly_four_tools():
    s = get_settings().model_copy(update={"llm_model": "gemini-3.5-flash", "google_api_key": "k"})
    g = build.build_agent(s, InMemorySaver())
    tools = g.nodes["tools"].bound.tools_by_name
    assert set(tools) == TOOLS
    assert "model" in g.nodes
    assert not {"write_todos", "ls", "read_file", "write_file", "edit_file", "task", "execute"} & set(tools)


@pytest.mark.asyncio
async def test_tokens_stream_from_model_node():
    agent = _agent(Scripted(replies=[AIMessage(content="hello there")]))
    ctx = _ctx()
    nodes, text = set(), ""
    async for mode, chunk in agent.astream(
        {"messages": [HumanMessage("hi")]},
        config={"configurable": {"thread_id": "t1"}}, context=ctx, stream_mode=["messages", "updates"],
    ):
        if mode == "messages":
            msg, meta = chunk
            if isinstance(msg, AIMessageChunk) and msg.text:
                nodes.add(meta["langgraph_node"])
                text += msg.text
    assert nodes == {"model"} and text == "hello there"


@pytest.mark.asyncio
async def test_resume_thread_with_old_deep_agent_state_keys():
    """A checkpoint written by create_deep_agent carries todos/files channels; resume must work."""
    from typing import Any

    from langchain.agents import create_agent
    from langchain.agents.middleware import AgentMiddleware, AgentState

    class OldState(AgentState):
        todos: list[dict[str, Any]]
        files: dict[str, Any]

    class OldDeepAgentState(AgentMiddleware):
        state_schema = OldState

    saver = InMemorySaver()
    cfg = {"configurable": {"thread_id": "old"}}
    old = create_agent(
        model=Scripted(replies=[AIMessage(content="first")]), tools=[], checkpointer=saver,
        middleware=[OldDeepAgentState()], context_schema=CaseContext,
    )
    await old.aupdate_state(
        cfg,
        {"messages": [HumanMessage("q0")], "todos": [{"content": "x", "status": "pending"}],
         "files": {"/a.txt": {"content": "hi"}}},
    )
    st = await old.aget_state(cfg)
    assert st.values.get("todos") and st.values.get("files")

    new = _agent(Scripted(replies=[AIMessage(content="second")]), saver)
    res = await new.ainvoke({"messages": [HumanMessage("q1")]}, config=cfg, context=_ctx())
    assert res["messages"][-1].content == "second"
    assert [m.content for m in res["messages"] if isinstance(m, HumanMessage)] == ["q0", "q1"]


@pytest.mark.asyncio
async def test_interrupted_tool_call_is_patched():
    saver = InMemorySaver()
    cfg = {"configurable": {"thread_id": "dangling"}}
    model = Scripted(replies=[AIMessage(content="ok")])
    agent = _agent(model, saver)
    dangling = AIMessage(content="", tool_calls=[{"name": "search_case_documents", "args": {}, "id": "call_1"}])
    await agent.aupdate_state(cfg, {"messages": [HumanMessage("q0"), dangling]})
    res = await agent.ainvoke({"messages": [HumanMessage("q1")]}, config=cfg, context=_ctx())
    sent = model.seen[0]
    tms = [m for m in sent if isinstance(m, ToolMessage)]
    assert len(tms) == 1 and tms[0].tool_call_id == "call_1" and tms[0].status == "error"
    assert sent.index(tms[0]) == sent.index(dangling) + 1
    assert res["messages"][-1].content == "ok"
