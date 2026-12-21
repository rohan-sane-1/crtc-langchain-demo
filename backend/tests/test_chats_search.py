"""GET /chats/search: titles and message text, only the caller's chats, LIKE wildcards escaped."""

import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from app.auth import current_user
from app.db import get_session
from app.main import app
from app.models import Chat, ChatMessage, User
from app.routes.chats import snippet


@pytest.fixture
async def env(db_session):
    s = db_session
    async with s.maker().bind.begin() as conn:
        await conn.run_sync(lambda c: ChatMessage.metadata.create_all(c, tables=[ChatMessage.__table__]))
    alice = User(id=uuid.uuid4(), google_sub="a", email="a@example.com")
    bob = User(id=uuid.uuid4(), google_sub="b", email="b@example.com")
    s.add_all([alice, bob])
    await s.commit()
    rates = Chat(user_id=alice.id, title="Wholesale rates review")
    other = Chat(user_id=alice.id, title="Bell Aliant tariff notice")
    pct = Chat(user_id=alice.id, title="Discount of 100% off")
    bobs = Chat(user_id=bob.id, title="Wholesale rates for Bob")
    s.add_all([rates, other, pct, bobs])
    await s.commit()
    s.add_all(
        [
            ChatMessage(chat_id=other.id, role="user", content="What does the staff letter ask for?"),
            ChatMessage(
                chat_id=other.id,
                role="assistant",
                content="**Staff letter**\n\nIt asks Bell Aliant to justify the non-published listings fee [c1].",
            ),
            ChatMessage(chat_id=bobs.id, role="user", content="non-published listings again"),
        ]
    )
    await s.commit()

    async def _session():
        async with s.maker() as sess:
            yield sess

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[current_user] = lambda: alice
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c, {"rates": rates, "other": other, "pct": pct}
    app.dependency_overrides.clear()


async def search(c, q):
    r = await c.get("/chats/search", params={"q": q})
    assert r.status_code == 200, r.text
    return r.json()


async def test_finds_by_title_and_by_message_text_with_a_snippet(env):
    c, chats = env
    hits = await search(c, "wholesale")
    assert [h["id"] for h in hits] == [str(chats["rates"].id)]
    assert hits[0]["match"] == "title" and hits[0]["snippet"] is None

    hits = await search(c, "NON-PUBLISHED listings")
    assert [h["id"] for h in hits] == [str(chats["other"].id)]  # never Bob's chat
    assert hits[0]["match"] == "message"
    assert "non-published listings" in hits[0]["snippet"]
    assert "[c1]" not in hits[0]["snippet"] and "**" not in hits[0]["snippet"]


async def test_like_wildcards_are_literal_and_short_queries_are_refused(env):
    c, chats = env
    assert [h["id"] for h in await search(c, "100%")] == [str(chats["pct"].id)]
    assert await search(c, "%%") == []
    assert await search(c, "a_b") == []
    assert (await c.get("/chats/search", params={"q": "a"})).status_code == 422


def test_snippet_centres_on_the_match():
    text = "word " * 100 + "needle" + " word" * 100
    out = snippet(text, "needle", width=40)
    assert "needle" in out and out.startswith("…") and out.endswith("…")
    assert len(out) <= 42
