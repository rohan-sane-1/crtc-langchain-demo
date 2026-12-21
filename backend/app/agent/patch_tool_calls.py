"""Repair dangling tool calls in a resumed thread.

If a turn was interrupted (server restart, cancel, crash) between the model asking for a tool and
the tool answering, the saved history ends with an AI tool call that has no ToolMessage. Gemini
rejects such a history, so every later turn in that chat would fail. Before each run we add an
error ToolMessage for every unanswered call.

Ported from deepagents' PatchToolCallsMiddleware (a few lines), so the app no longer needs
deepagents and its filesystem/todo/sub-agent machinery.
"""

from typing import Any

from langchain.agents.middleware import AgentMiddleware, AgentState
from langchain_core.messages import AIMessage, AnyMessage, RemoveMessage, ToolMessage
from langgraph.graph.message import REMOVE_ALL_MESSAGES
from langgraph.runtime import Runtime


class PatchToolCallsMiddleware(AgentMiddleware):
    def before_agent(self, state: AgentState, runtime: Runtime[Any]) -> dict[str, Any] | None:
        messages = state["messages"]
        if not messages:
            return None
        answered = {m.tool_call_id for m in messages if m.type == "tool"}
        if not any(
            tc["id"] is not None and tc["id"] not in answered
            for m in messages
            if isinstance(m, AIMessage)
            for tc in (*m.tool_calls, *m.invalid_tool_calls)
        ):
            return None

        patched: list[AnyMessage] = []
        for m in messages:
            patched.append(m)
            if not isinstance(m, AIMessage):
                continue
            for tc in (*m.tool_calls, *m.invalid_tool_calls):
                tcid = tc["id"]
                if tcid is None or tcid in answered:
                    continue
                name = tc["name"] or "unknown"
                if tc.get("type") == "invalid_tool_call":
                    content = f"Tool call {name} with id {tcid} could not be executed - arguments were malformed or truncated."
                else:
                    content = (
                        f"Tool call {name} with id {tcid} did not complete - no result was recorded. "
                        "It may have been cancelled or interrupted."
                    )
                patched.append(ToolMessage(content=content, name=name, tool_call_id=tcid, status="error"))
        return {"messages": [RemoveMessage(id=REMOVE_ALL_MESSAGES), *patched]}
