from typing import Any

from langchain.agents import create_agent
from langchain_google_genai import ChatGoogleGenerativeAI

from app.agent.breaker import CooldownFallbackMiddleware
from app.agent.context import CaseContext
from app.agent.history import BoundedHistoryMiddleware
from app.agent.patch_tool_calls import PatchToolCallsMiddleware
from app.agent.prompts import SYSTEM_PROMPT
from app.agent.tools.kb_sync import check_kb_status, refresh_knowledge_base
from app.agent.tools.search import get_paragraphs, search_case_documents
from app.config import Settings


def build_agent(settings: Settings, checkpointer: Any):
    if not settings.llm_model:
        raise RuntimeError("LLM_MODEL is not set (copy an exact Gemini model id from AI Studio)")
    if not settings.google_api_key:
        raise RuntimeError("GOOGLE_API_KEY is not set")
    def chat(name: str, timeout: float) -> ChatGoogleGenerativeAI:
        # max_retries=1 means a single attempt: the SDK's hidden retries are what made a 503 take
        # 80+ s. Failover to the next model is done by CooldownFallbackMiddleware instead.
        kwargs: dict[str, Any] = {
            "model": name,
            "api_key": settings.google_api_key,
            "temperature": 0.2,
            "timeout": timeout,
            "max_retries": 1,
            "max_output_tokens": settings.llm_max_output_tokens,
        }
        if settings.llm_thinking_level:
            kwargs["thinking_level"] = settings.llm_thinking_level
        return ChatGoogleGenerativeAI(**kwargs)

    tools = [check_kb_status, refresh_knowledge_base, search_case_documents, get_paragraphs]
    fallbacks = [
        chat(m.strip(), settings.llm_fallback_timeout_s)
        for m in settings.llm_fallback_models.split(",")
        if m.strip()
    ]
    middleware: list[Any] = []
    if fallbacks:
        middleware.append(
            CooldownFallbackMiddleware(
                *fallbacks,
                cooldown_s=settings.llm_breaker_s,
                first_chunk_timeout_s=settings.llm_first_chunk_timeout_s,
            )
        )
    middleware.append(PatchToolCallsMiddleware())
    middleware.append(BoundedHistoryMiddleware(allowed_tools={t.name for t in tools}))
    # create_agent, not deepagents' create_deep_agent: that added ~9 tools (files, todos, sub-agents)
    # and a long prompt this app never uses, which cost input tokens and extra LLM calls.
    return create_agent(
        model=chat(settings.llm_model, settings.llm_timeout_s),
        middleware=middleware,
        tools=tools,
        system_prompt=SYSTEM_PROMPT,
        context_schema=CaseContext,
        checkpointer=checkpointer,
        name="crtc_copilot",
    )
