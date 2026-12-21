"""Bounded history for the model call (not persisted: the checkpoint keeps the full record).

Every turn adds several KB of ``<source_text>`` tool results, and the prompt forbids citing ids from
earlier turns, so old tool results are dead weight. Before each model call this middleware:
- replaces the content of ToolMessages from earlier turns (before the last human message) with a
  one-line stub; the current turn is left intact;
- neutralizes calls to tools that no longer exist (an old deepagents thread: ls, read_file,
  write_todos, task...): the AI message keeps its text but loses those calls, and their
  ToolMessages are dropped, so the provider never sees an undeclared tool.
"""

from collections.abc import Awaitable, Callable

from langchain.agents.middleware import AgentMiddleware
from langchain.agents.middleware.types import ModelRequest, ModelResponse
from langchain_core.messages import AIMessage, AnyMessage, ToolMessage

STUB = "[earlier tool result omitted; search again if you need it. Do not cite it.]"


def bound_history(messages: list[AnyMessage], allowed_tools: set[str] | None) -> list[AnyMessage]:
    last_human = max((i for i, m in enumerate(messages) if m.type == "human"), default=-1)
    dropped: set[str] = set()
    out: list[tuple[int, AnyMessage]] = []
    for i, m in enumerate(messages):
        if allowed_tools is not None and isinstance(m, AIMessage) and m.tool_calls:
            gone = {tc["id"] for tc in m.tool_calls if tc["name"] not in allowed_tools}
            if gone:
                dropped |= gone
                kept = [tc for tc in m.tool_calls if tc["id"] not in gone]
                m = m.model_copy(update={"tool_calls": kept})
                if not kept and not m.text:
                    continue  # nothing left to send
        out.append((i, m))
    result: list[AnyMessage] = []
    for i, m in out:
        if isinstance(m, ToolMessage):
            if m.tool_call_id in dropped:
                continue
            if i < last_human and m.content != STUB:
                m = m.model_copy(update={"content": STUB})
        result.append(m)
    return result


class BoundedHistoryMiddleware(AgentMiddleware):
    def __init__(self, allowed_tools: set[str] | None = None) -> None:
        super().__init__()
        self.allowed_tools = allowed_tools

    def _req(self, request: ModelRequest) -> ModelRequest:
        return request.override(messages=bound_history(request.messages, self.allowed_tools))

    async def awrap_model_call(
        self, request: ModelRequest, handler: Callable[[ModelRequest], Awaitable[ModelResponse]]
    ):
        return await handler(self._req(request))

    def wrap_model_call(
        self, request: ModelRequest, handler: Callable[[ModelRequest], ModelResponse]
    ):
        return handler(self._req(request))
