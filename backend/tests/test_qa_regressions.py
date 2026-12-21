"""QA sweep: hostile / edge-case probes that were not covered elsewhere."""

import asyncio
import uuid
import zipfile
import io
from datetime import timedelta
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from app import auth
from app.config import get_settings
from app.main import app
from app.models import Chat, ChatMessage, User
from tests.fakes import make_pdf, make_zip
from tests.test_messages_api import FakeAgent, env as _env  # noqa: F401  (fixture)
from tests.test_messages_api import post
from tests.test_sync_api import ORIGIN, api  # noqa: F401  (fixture)


async def drain():
    from app.routes import sync as sync_routes

    await asyncio.gather(*sync_routes.background_tasks(), return_exceptions=True)


# ----------------------------------------------------------------------------- auth


async def test_expired_session_cookie_is_401(monkeypatch):
    uid = uuid.uuid4()
    cookie = auth._serializer().dumps(str(uid))
    monkeypatch.setattr(auth, "SESSION_MAX_AGE", -1)  # every cookie is now older than max age
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.get("/auth/me", cookies={auth.COOKIE_NAME: cookie})
    assert r.status_code == 401


# ----------------------------------------------------------------------------- tenancy


async def test_feedback_on_another_users_message_is_404(_env):
    env = _env
    async with env.maker() as s:
        m = ChatMessage(chat_id=env.chat.id, role="assistant", content="hi", run_id=None)
        s.add(m)
        await s.commit()
        mid = m.id
    url = f"/chats/{env.chat.id}/messages/{mid}/feedback"
    assert (await env.client.post(url, json={"score": 1}, headers={"Origin": "http://localhost:3000"})).status_code == 202
    env.current["user"] = env.bob
    r = await env.client.post(url, json={"score": 1}, headers={"Origin": "http://localhost:3000"})
    assert r.status_code == 404
    assert (await env.client.get("/chats")).json() == []  # bob sees none of alice's chats
    assert (await env.client.get(f"/chats/{env.chat.id}")).status_code == 404


async def test_user_message_is_saved_even_when_the_agent_fails_and_chat_unblocks(_env):
    env = _env

    class Boom:
        async def astream(self, *a, **k):
            raise RuntimeError("llm down")
            yield  # pragma: no cover

    app.state.agent = Boom()
    r = await post(env, {"content": "hello?"})
    assert "event: error" in r.text.replace("\r", "")
    assert "llm down" not in r.text  # no internals leaked to the client
    # the in-flight guard was released: the next turn is accepted, not 409
    app.state.agent = FakeAgent(["Ok [c1]."])
    assert (await post(env, {"content": "again"})).status_code == 200


# ----------------------------------------------------------------------------- uploads


async def test_oversize_upload_is_413_and_leaves_no_temp_file(api, monkeypatch, tmp_path):
    import tempfile
    from pathlib import Path

    monkeypatch.setattr(get_settings(), "kb_max_upload_bytes", 2048)
    before = set(Path(tempfile.gettempdir()).glob("crtc-upload-*"))
    r = await api.post(
        f"/cases/{api.case.id}/upload",
        files={"file": ("big.pdf", b"%PDF-" + b"0" * 5000, "application/pdf")},
        headers=ORIGIN,
    )
    assert r.status_code == 413
    assert set(Path(tempfile.gettempdir()).glob("crtc-upload-*")) == before


async def test_upload_with_path_traversal_zip_is_refused_not_extracted(api):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("../../evil.pdf", make_pdf(["1. x"]))
    r = await api.post(
        f"/cases/{api.case.id}/upload",
        files={"file": ("a.zip", buf.getvalue(), "application/zip")},
        headers=ORIGIN,
    )
    assert r.status_code == 202
    await drain()
    st = (await api.get(f"/cases/{api.case.id}/sync-status")).json()

    assert st["last_result"]["status"] == "upload_failed"
    assert "path_traversal" in st["last_result"]["error"]
    assert st["coverage"]["embedded"] == 0


async def test_upload_zip_bomb_is_refused(api):
    r = await api.post(
        f"/cases/{api.case.id}/upload",
        files={"file": ("bomb.zip", make_zip({"a.pdf": b"\0" * (20 * 1024 * 1024)}), "application/zip")},
        headers=ORIGIN,
    )
    assert r.status_code == 202
    await drain()
    st = (await api.get(f"/cases/{api.case.id}/sync-status")).json()
    assert st["last_result"]["status"] == "upload_failed" and "zip_bomb" in st["last_result"]["error"]


async def test_upload_filename_with_path_and_junk_is_only_a_display_name(api):
    pdf = make_pdf([f"{n}. Paragraph {n} of an uploaded document." for n in range(1, 5)])
    r = await api.post(
        f"/cases/{api.case.id}/upload",
        files={"file": ("../..".replace("/", chr(92)) + chr(92) + "x<script>.pdf", pdf, "application/pdf")},
        headers=ORIGIN,
    )
    assert r.status_code == 202
    await drain()
    st = (await api.get(f"/cases/{api.case.id}/sync-status")).json()
    assert st["last_result"]["embedded"] == 1


def test_zip_whose_first_member_is_a_stored_pdf_is_a_zip_not_a_pdf():
    """QA: detect_type used to look for %PDF- before the ZIP magic, so a ZIP holding a STORED
    (uncompressed) PDF was refused as 'type_mismatch: claimed zip, detected pdf'."""
    from app.ingest import filetype

    data = make_zip({"a.pdf": make_pdf(["1. Hello."])}, compress=zipfile.ZIP_STORED)
    assert b"%PDF-" in data[:1024]
    assert filetype.detect_type(data).type == filetype.ZIP


async def test_upload_of_zip_with_stored_pdf_is_ingested(api):
    pdf = make_pdf([f"{n}. Paragraph {n} of an uploaded document." for n in range(1, 5)])
    data = make_zip({"Mine.pdf": pdf}, compress=zipfile.ZIP_STORED)
    r = await api.post(
        f"/cases/{api.case.id}/upload",
        files={"file": ("docs.zip", data, "application/zip")},
        headers=ORIGIN,
    )
    assert r.status_code == 202
    await drain()
    st = (await api.get(f"/cases/{api.case.id}/sync-status")).json()
    assert st["last_result"]["embedded"] == 1 and not st["last_result"]["rejected"]


# ----------------------------------------------------------------------------- CRTC politeness


def test_every_sync_path_shares_one_crtc_client():
    """The 1 request / interval limit only holds across concurrent syncs if they share a client."""
    from app.crtc.cases import get_default_client

    assert get_default_client() is get_default_client()
    import inspect

    from app.ingest import pipeline

    assert "client=get_default_client()" in inspect.getsource(pipeline.default_deps)


async def test_concurrent_callers_of_one_client_are_spaced_by_the_interval():
    import time

    import httpx

    from app.crtc.client import CrtcClient

    stamps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        stamps.append(time.monotonic())
        return httpx.Response(200, content=b"{}")

    async def public(host: str) -> list[str]:
        return ["52.60.1.1"]

    client = CrtcClient(
        transport=httpx.MockTransport(handler), resolver=public, min_interval_s=0.2
    )
    url = "https://applications.crtc.gc.ca/a"
    await asyncio.gather(*(client.fetch(url) for _ in range(4)))  # 4 "syncs" at once
    gaps = [b - a for a, b in zip(stamps, stamps[1:])]
    assert len(stamps) == 4 and all(g >= 0.17 for g in gaps), gaps
