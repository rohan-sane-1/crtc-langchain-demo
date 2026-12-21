import re
import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import current_user
from app.db import get_session
from app.models import Case, Chat, ChatMessage, User

router = APIRouter(prefix="/chats", tags=["chats"])


class ChatOut(BaseModel):
    id: uuid.UUID
    title: str
    case_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class ChatCreate(BaseModel):
    title: str = Field(default="New chat", max_length=200)


@router.get("", response_model=list[ChatOut])
async def list_chats(
    user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
) -> list[Chat]:
    result = await session.scalars(
        select(Chat).where(Chat.user_id == user.id).order_by(Chat.updated_at.desc())
    )
    return list(result)


class ChatSearchHit(ChatOut):
    match: Literal["title", "message"]
    snippet: str | None = None


SNIPPET_CHARS = 140
_MARKUP_RE = re.compile(r"\[c?\d+\]|[*_`#>]+")  # citation markers and markdown syntax


def _like_escape(q: str) -> str:
    return q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def snippet(text: str, q: str, width: int = SNIPPET_CHARS) -> str:
    """About `width` characters of plain text around the first match of `q`."""
    clean = " ".join(_MARKUP_RE.sub("", text).split())
    at = clean.lower().find(q.lower())
    if at < 0:
        return clean[:width] + ("…" if len(clean) > width else "")
    start = max(0, at - (width - len(q)) // 2)
    end = min(len(clean), start + width)
    start = max(0, end - width)
    return ("…" if start > 0 else "") + clean[start:end].strip() + ("…" if end < len(clean) else "")


@router.get("/search", response_model=list[ChatSearchHit])
async def search_chats(
    q: str = Query(..., min_length=2, max_length=200),
    limit: int = Query(20, ge=1, le=50),
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> list[ChatSearchHit]:
    """The user's chats whose title or messages contain `q` (case-insensitive). Title matches
    first, then the most recently active; each message match carries a short snippet."""
    q = " ".join(q.split())
    if len(q) < 2:
        return []
    pattern = f"%{_like_escape(q)}%"
    title_hits = list(
        await session.scalars(
            select(Chat)
            .where(Chat.user_id == user.id, Chat.title.ilike(pattern, escape="\\"))
            .order_by(Chat.updated_at.desc())
            .limit(limit)
        )
    )
    seen = {c.id for c in title_hits}
    hits = [ChatSearchHit(**ChatOut.model_validate(c).model_dump(), match="title") for c in title_hits]
    if len(hits) < limit:
        rows = (
            await session.execute(
                select(Chat, ChatMessage.content)
                .join(ChatMessage, ChatMessage.chat_id == Chat.id)
                .where(Chat.user_id == user.id, ChatMessage.content.ilike(pattern, escape="\\"))
                .order_by(Chat.updated_at.desc(), ChatMessage.created_at.asc())
                .limit(500)
            )
        ).all()
        for chat, content in rows:
            if chat.id in seen:
                continue
            seen.add(chat.id)
            hits.append(
                ChatSearchHit(**ChatOut.model_validate(chat).model_dump(), match="message", snippet=snippet(content, q))
            )
            if len(hits) >= limit:
                break
    return hits


@router.post("", response_model=ChatOut, status_code=status.HTTP_201_CREATED)
async def create_chat(
    body: ChatCreate | None = None,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> Chat:
    chat = Chat(user_id=user.id, title=(body.title if body else "New chat"))
    session.add(chat)
    await session.commit()
    await session.refresh(chat)
    return chat


@router.get("/{chat_id}", response_model=ChatOut)
async def get_chat(
    chat_id: uuid.UUID,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> Chat:
    # Ownership is part of the query: another user's chat id is indistinguishable from a missing one.
    chat = await session.scalar(select(Chat).where(Chat.id == chat_id, Chat.user_id == user.id))
    if chat is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Chat not found")
    return chat


class ChatCaseAttach(BaseModel):
    case_id: uuid.UUID


@router.patch("/{chat_id}", response_model=ChatOut)
async def attach_case(
    chat_id: uuid.UUID,
    body: ChatCaseAttach,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> Chat:
    """Attach a case to the user's chat. Origin/CSRF is enforced app-wide for non-GET routes.

    One chat = one case: re-attaching the same case is a no-op; a different case is a 409
    (start a new chat to switch)."""
    # Ownership is part of the query: someone else's chat looks exactly like a missing one.
    chat = await session.scalar(select(Chat).where(Chat.id == chat_id, Chat.user_id == user.id))
    if chat is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Chat not found")
    case = await session.get(Case, body.case_id)
    if case is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Case not found")
    if chat.case_id is not None and chat.case_id != case.id:
        raise HTTPException(status.HTTP_409_CONFLICT, "Chat already has a case; start a new chat")
    if chat.case_id is None:
        chat.case_id = case.id
        await session.commit()
        await session.refresh(chat)
    return chat
