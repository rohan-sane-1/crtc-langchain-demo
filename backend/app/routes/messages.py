"""Chat messages: history, streaming turns (SSE) and feedback.

POST /chats/{id}/messages   {content} (or legacy {open: true}, no longer sent) -> text/event-stream
GET  /chats/{id}/messages                              -> display history
POST /chats/{id}/messages/{mid}/feedback {score: 0|1}  -> LangSmith user_score
POST /chats/{id}/turn/cancel                           -> 204 nothing running; 202 once stopped

The agent turn runs in its own asyncio task and pushes events onto a queue; the SSE response
only drains the queue. So a closed tab does not lose the answer: it is still validated, saved
and traced, and shows up in the history.

SSE events: status | token | tool_start | tool_end | progress | final | stopped | error | skip.
"""

import asyncio
import hashlib
import json
import logging
import math
import uuid
from datetime import datetime
from typing import Annotated, Any

import langsmith as ls
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi import status as http_status
from langchain_core.messages import AIMessage, AIMessageChunk
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sse_starlette.sse import EventSourceResponse

from app.agent.citations import build_structured_answer, repair_prompt
from app.agent.context import CaseContext, coverage_line
from app.agent.prompts import OPEN_INSTRUCTION
from app.agent.timing import TurnTimer
from app.auth import current_user
from app.config import get_settings
from app.db import get_session
from app.ingest import runner
from app.ingest.status import coverage, progress_registry
from app.models import Case, Chat, ChatMessage, User
from app.ratelimit import SlidingWindowLimiter

log = logging.getLogger(__name__)
router = APIRouter(prefix="/chats", tags=["messages"])

_s = get_settings()
chat_limiter = SlidingWindowLimiter(_s.chat_rate_limit, _s.chat_rate_window_s)
cancel_limiter = SlidingWindowLimiter(30, 60)
CANCEL_WAIT_S = 5.0
STOPPED_TEXT = "Stopped."
TIMEOUT_TEXT = "This answer took too long and was stopped. Try again."
_tasks: set[asyncio.Task] = set()


class _Turn:
    """The per-chat slot. Reserved synchronously (task None) before the first await, then bound
    to the turn task. state: running (agent phase, may be cancelled) -> committing (answer is
    being saved, never cancelled) | stopping (Stop or deadline; the one terminal message is the
    "Stopped."/timeout text)."""

    __slots__ = ("state", "task")

    def __init__(self) -> None:
        self.task: asyncio.Task | None = None
        self.state = "running"


_active: dict[uuid.UUID, _Turn] = {}  # chats with a turn in flight


def _release(chat_id: uuid.UUID, turn: _Turn) -> None:
    """Free the slot only if it still belongs to this turn."""
    if _active.get(chat_id) is turn:
        del _active[chat_id]


async def _uncancellable(coro):
    """Run a save to completion even if the awaiting task is cancelled (once or repeatedly)."""
    inner = asyncio.ensure_future(coro)
    while True:
        try:
            return await asyncio.shield(inner)
        except asyncio.CancelledError:
            if inner.cancelled():
                raise
            if inner.done():
                return inner.result()

TOOL_LABELS = {
    "check_kb_status": "Checking knowledge base…",
    "refresh_knowledge_base": "Adding new documents to the knowledge base…",
    "search_case_documents": "Searching documents…",
    "get_paragraphs": "Reading paragraphs…",
    "task": "Researching…",
}


class MessageIn(BaseModel):
    content: str | None = Field(default=None, max_length=get_settings().max_question_chars)
    open: bool = False

    @model_validator(mode="after")
    def _one_of(self):
        if not self.open and not (self.content and self.content.strip()):
            raise ValueError("content is required")
        return self


class MessageOut(BaseModel):
    id: uuid.UUID
    role: str
    content: str
    structured: dict | None
    run_id: str | None
    created_at: datetime

    model_config = {"from_attributes": True}


async def _own_chat(session: AsyncSession, chat_id: uuid.UUID, user: User) -> Chat:
    chat = await session.scalar(select(Chat).where(Chat.id == chat_id, Chat.user_id == user.id))
    if chat is None:
        raise HTTPException(http_status.HTTP_404_NOT_FOUND, "Chat not found")
    return chat


@router.get("/{chat_id}/messages", response_model=list[MessageOut])
async def list_messages(
    chat_id: uuid.UUID,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> list[ChatMessage]:
    await _own_chat(session, chat_id, user)
    rows = await session.scalars(
        select(ChatMessage).where(ChatMessage.chat_id == chat_id).order_by(ChatMessage.created_at)
    )
    return list(rows)


def user_hash(user_id: uuid.UUID) -> str:
    """Pseudonymous id for traces. Never the email."""
    return hashlib.sha256(str(user_id).encode()).hexdigest()[:12]


def _sse(event: str, data: dict[str, Any]) -> dict[str, str]:
    return {"event": event, "data": json.dumps(data, default=str)}


@router.post("/{chat_id}/messages")
async def post_message(
    chat_id: uuid.UUID,
    body: MessageIn,
    request: Request,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> EventSourceResponse:
    chat = await _own_chat(session, chat_id, user)
    if chat.case_id is None:
        raise HTTPException(http_status.HTTP_409_CONFLICT, "Pick a case for this chat first")
    case = await session.get(Case, chat.case_id)
    if case is None:
        raise HTTPException(http_status.HTTP_404_NOT_FOUND, "Case not found")
    agent = getattr(request.app.state, "agent", None)
    if agent is None:
        raise HTTPException(http_status.HTTP_503_SERVICE_UNAVAILABLE, "Agent is not available")

    if body.open:
        existing = await session.scalar(
            select(func.count()).select_from(ChatMessage).where(ChatMessage.chat_id == chat_id)
        )
        if existing:
            return EventSourceResponse(_one(_sse("skip", {"reason": "already opened"})))
    # Busy check first: a rejected 409 must not use up a rate-limit slot. The slot is reserved
    # in the same step (no await between), so two concurrent POSTs cannot both pass.
    if chat_id in _active:
        raise HTTPException(http_status.HTTP_409_CONFLICT, "Still answering the previous message")
    turn = _Turn()
    _active[chat_id] = turn
    try:
        wait = chat_limiter.hit(str(user.id))
        if wait is not None:
            raise HTTPException(
                http_status.HTTP_429_TOO_MANY_REQUESTS,
                "Too many messages; try again shortly",
                headers={"Retry-After": str(max(1, math.ceil(wait)))},
            )

        question = OPEN_INSTRUCTION if body.open else (body.content or "").strip()
        if not body.open:
            session.add(ChatMessage(chat_id=chat_id, role="user", content=question))
            if chat.title == "New chat":
                chat.title = question[:60]
            await session.commit()

        ctx = CaseContext(
            user_id=user.id, chat_id=chat_id, case_id=case.id, notice_number=case.notice_number
        )
        queue: asyncio.Queue[dict[str, str] | None] = asyncio.Queue()
        maker = async_sessionmaker(bind=session.bind, expire_on_commit=False)
        task = asyncio.create_task(_run_turn(agent, ctx, question, body.open, queue, maker, turn))
    except BaseException:
        _release(chat_id, turn)
        raise
    turn.task = task
    _tasks.add(task)

    def _done(t: asyncio.Task) -> None:
        # Backstop for a task cancelled before it ever ran (its own finally never executes).
        _tasks.discard(t)
        _release(chat_id, turn)
        queue.put_nowait(None)

    task.add_done_callback(_done)
    return EventSourceResponse(_drain(queue), ping=15)


@router.post("/{chat_id}/turn/cancel")
async def cancel_turn(
    chat_id: uuid.UUID,
    user: Annotated[User, Depends(current_user)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    """Stop the running answer. 204 if nothing is running; 202 once the turn has ended."""
    await _own_chat(session, chat_id, user)
    await session.close()  # give the pooled connection back before any waiting
    wait = cancel_limiter.hit(str(user.id))
    if wait is not None:
        raise HTTPException(
            http_status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many requests; try again shortly",
            headers={"Retry-After": str(max(1, math.ceil(wait)))},
        )
    turn = _active.get(chat_id)
    task = turn.task if turn else None
    if task is None or task.done():
        return Response(status_code=http_status.HTTP_204_NO_CONTENT)
    if turn.state == "stopping":
        return Response(status_code=http_status.HTTP_202_ACCEPTED)
    if turn.state == "running":  # a turn that is saving its answer is left to finish
        turn.state = "stopping"
        task.cancel()
    await asyncio.wait({task}, timeout=CANCEL_WAIT_S)
    return Response(status_code=http_status.HTTP_202_ACCEPTED)


async def _one(item: dict[str, str]):
    yield item


async def _drain(queue: asyncio.Queue):
    while (item := await queue.get()) is not None:
        yield item


async def _stream_agent(agent, payload, config, ctx, queue) -> None:
    """Run one agent invocation, forwarding tokens and tool events to the queue."""
    pollers: dict[str, asyncio.Task] = {}

    async def poll_progress() -> None:
        while True:
            p = progress_registry.peek(ctx.case_id)
            if p is not None:
                queue.put_nowait(_sse("progress", p.as_dict()))
            await asyncio.sleep(2)

    try:
        async for mode, chunk in agent.astream(
            payload,
            config=config,
            context=ctx,
            stream_mode=["messages", "updates"],
        ):
            if mode == "messages":
                msg, meta = chunk
                if (
                    isinstance(msg, AIMessageChunk)
                    and meta.get("langgraph_node") == "model"
                    and not msg.tool_call_chunks
                ):
                    text = str(msg.text)
                    if text:
                        queue.put_nowait(_sse("token", {"text": text}))
            elif mode == "updates" and isinstance(chunk, dict):
                for update in chunk.values():
                    for m in (update or {}).get("messages", []) if isinstance(update, dict) else []:
                        if isinstance(m, AIMessage):
                            for tc in m.tool_calls:
                                name = tc["name"]
                                queue.put_nowait(
                                    _sse(
                                        "tool_start",
                                        {"name": name, "label": TOOL_LABELS.get(name, name)},
                                    )
                                )
                                if name == "refresh_knowledge_base":
                                    pollers[tc["id"]] = asyncio.create_task(poll_progress())
                        elif getattr(m, "type", "") == "tool":
                            if t := pollers.pop(getattr(m, "tool_call_id", ""), None):
                                t.cancel()
                            queue.put_nowait(_sse("tool_end", {"name": getattr(m, "name", "")}))
    finally:
        for t in pollers.values():
            t.cancel()


async def _turn_coverage(maker: async_sessionmaker, case_id: uuid.UUID) -> str:
    """The knowledge-base coverage line for this turn, from the database only (no CRTC request,
    never blocks on a sync). Never raises: on a database error the model is told it is unknown."""
    try:
        async with maker() as session:
            cov = await coverage(session, case_id)
        p = progress_registry.peek(case_id)
        sync = {
            "running": runner.is_running(case_id),
            "done": p.done if p else 0,
            "total": p.total if p else 0,
        }
        return coverage_line(cov, sync)
    except Exception as e:  # noqa: BLE001  (coverage must never fail a turn)
        log.warning("coverage unavailable (%s)", type(e).__name__)
        return "Coverage now: unknown (could not be read this turn); say so if it matters."


async def _final_text(agent, config) -> str:
    state = await agent.aget_state(config)
    for m in reversed(state.values.get("messages", [])):
        if isinstance(m, AIMessage) and not m.tool_calls:
            return str(m.text).strip()
    return ""


async def _save_terminal(maker: async_sessionmaker, chat_id: uuid.UUID, text: str):
    """Save the single terminal message of a stopped / timed-out turn, shielded from further
    cancels. Returns (message_id, structured); (None, None) if the save failed."""
    try:
        structured = build_structured_answer(text, {}, require_citations=False)
        message_id = await _uncancellable(_save_answer(maker, chat_id, text, structured, None))
        return message_id, structured
    except Exception as e:  # noqa: BLE001
        log.warning("could not save terminal message (%s)", type(e).__name__)
        return None, None


async def _feedback_later(run_id: str, structured: dict) -> None:
    try:
        await asyncio.to_thread(_auto_feedback, run_id, structured)
    except Exception as e:  # noqa: BLE001  (observability must never break anything)
        log.warning("auto feedback failed (%s)", type(e).__name__)


async def _run_turn(
    agent,
    ctx: CaseContext,
    question: str,
    is_open: bool,
    queue,
    maker: async_sessionmaker,
    turn: _Turn,
) -> None:
    s = get_settings()
    tracing = s.langsmith_tracing and bool(s.langsmith_api_key)
    metadata = {
        "user_hash": user_hash(ctx.user_id),
        "thread_id": str(ctx.chat_id),  # groups turns into one LangSmith thread
        "chat_id": str(ctx.chat_id),
        "case_id": str(ctx.case_id),
        "notice_number": ctx.notice_number,
        "app_version": s.app_version,
        "model": s.llm_model,
        "turn_kind": "open" if is_open else "question",
    }
    tags = ["chat", f"case:{ctx.notice_number}"]
    timer = TurnTimer()
    queue = timer.wrap(queue)
    config = {
        "callbacks": [timer],
        "configurable": {"thread_id": str(ctx.chat_id)},
        "recursion_limit": s.agent_recursion_limit,
        "metadata": metadata,
        "tags": tags,
    }
    run_id: str | None = None
    structured: dict | None = None
    text = ""
    saved = False
    deadline = asyncio.timeout(s.chat_turn_deadline_s)
    try:
        async with ls.trace(
            name="crtc_chat_turn",
            run_type="chain",
            inputs={"question": question},
            metadata=metadata,
            tags=tags,
            # Destination comes from LANGSMITH_AGENT_ID / LANGSMITH_AGENT_ENVIRONMENT (env).
        ) as rt:
            run_id = str(rt.id) if tracing else None
            cov_line = await _turn_coverage(maker, ctx.case_id)
            payload = {
                "messages": [
                    {"role": "user", "content": f"<kb_coverage>{cov_line}</kb_coverage>\n\n{question}"}
                ]
            }
            async with deadline:
                await _stream_agent(agent, payload, config, ctx, queue)
                text = await _final_text(agent, config)
                structured = build_structured_answer(
                    text, ctx.registry, require_citations=not is_open
                )
                if not structured["citation_valid"]:
                    queue.put_nowait(_sse("status", {"label": "Checking citations…"}))
                    payload = {
                        "messages": [{"role": "user", "content": repair_prompt(structured["warnings"])}]
                    }
                    await _stream_agent(agent, payload, config, ctx, queue)
                    text = await _final_text(agent, config) or text
                    structured = build_structured_answer(
                        text, ctx.registry, require_citations=not is_open
                    )
            rt.add_outputs(
                {
                    "answer": text,
                    "citation_valid": structured["citation_valid"],
                    "n_citations": structured["n_citations"],
                    "sources": [h.as_dict() | {"text": h.text[:300]} for h in ctx.registry.values()],
                }
            )
        # Past the agent phase: the answer save is the commit point. Stop no longer cancels the
        # task, and the save is shielded, so exactly one terminal message is written.
        turn.state = "committing"
        message_id = await _uncancellable(_save_answer(maker, ctx.chat_id, text, structured, run_id))
        saved = True
        queue.put_nowait(
            _sse("final", {"message_id": message_id, "run_id": run_id, "answer": structured})
        )
        # Free the slot and close the stream first; LangSmith feedback must not hold either.
        _release(ctx.chat_id, turn)
        queue.put_nowait(None)
        if run_id:
            fb = asyncio.create_task(_feedback_later(run_id, structured))
            _tasks.add(fb)
            fb.add_done_callback(_tasks.discard)
    except asyncio.CancelledError:
        # User pressed Stop. A dangling tool call is repaired by the agent's tool-call patching
        # middleware (deepagents PatchToolCallsMiddleware) at the start of the next turn.
        if not saved:
            turn.state = "stopping"
            message_id, stopped = await _save_terminal(maker, ctx.chat_id, STOPPED_TEXT)
            queue.put_nowait(_sse("stopped", {"message_id": message_id, "answer": stopped}))
    except TimeoutError:
        if deadline.expired() and not saved:
            turn.state = "stopping"
            log.warning("chat turn exceeded %.0fs deadline", s.chat_turn_deadline_s)
            message_id, _ = await _save_terminal(maker, ctx.chat_id, TIMEOUT_TEXT)
            queue.put_nowait(_sse("error", {"message": TIMEOUT_TEXT, "message_id": message_id}))
        else:  # some other timeout inside the turn
            log.exception("chat turn failed (TimeoutError)")
            queue.put_nowait(
                _sse("error", {"message": "Sorry, something went wrong answering that. Please try again."})
            )
    except Exception as e:
        log.exception("chat turn failed (%s)", type(e).__name__)
        queue.put_nowait(
            _sse("error", {"message": "Sorry, something went wrong answering that. Please try again."})
        )
    finally:
        # One line per turn; counts and model ids only, no user content.
        log.info(
            "turn_timing %s",
            json.dumps({"kind": metadata["turn_kind"], "ok": structured is not None} | timer.summary()),
        )
        _release(ctx.chat_id, turn)
        queue.put_nowait(None)


async def _save_answer(
    maker: async_sessionmaker, chat_id: uuid.UUID, text: str, structured: dict, run_id: str | None
) -> str:
    async with maker() as session:
        row = ChatMessage(
            chat_id=chat_id, role="assistant", content=text, structured=structured, run_id=run_id
        )
        session.add(row)
        chat = await session.get(Chat, chat_id)
        if chat is not None:
            chat.updated_at = func.now()
        await session.commit()
        return str(row.id)


def _auto_feedback(run_id: str, structured: dict) -> None:
    try:
        client = ls.Client()
        client.create_feedback(
            run_id, key="citation_valid", score=1.0 if structured["citation_valid"] else 0.0
        )
        client.create_feedback(run_id, key="n_citations", value=structured["n_citations"])
    except Exception as e:  # observability must never break the chat
        log.warning("auto feedback failed (%s)", type(e).__name__)


class FeedbackIn(BaseModel):
    score: int = Field(ge=0, le=1)


@router.post("/{chat_id}/messages/{message_id}/feedback", status_code=http_status.HTTP_202_ACCEPTED)
async def message_feedback(
    chat_id: uuid.UUID,
    message_id: uuid.UUID,
    body: FeedbackIn,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> dict[str, bool]:
    await _own_chat(session, chat_id, user)
    msg = await session.scalar(
        select(ChatMessage).where(
            ChatMessage.id == message_id,
            ChatMessage.chat_id == chat_id,
            ChatMessage.role == "assistant",
        )
    )
    if msg is None:
        raise HTTPException(http_status.HTTP_404_NOT_FOUND, "Message not found")
    sent = False
    if msg.run_id:
        try:
            await asyncio.to_thread(
                ls.Client().create_feedback, msg.run_id, key="user_score", score=float(body.score)
            )
            sent = True
        except Exception as e:
            log.warning("user feedback failed (%s)", type(e).__name__)
    return {"recorded": sent}
