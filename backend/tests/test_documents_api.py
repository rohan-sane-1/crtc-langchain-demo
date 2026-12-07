"""GET /documents/{id}/download: serves the stored original as an attachment."""

import uuid
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from app.db import get_session
from app.ingest.store import OriginalsStore
from app.main import app
from app.models import Case, Document, DocumentStatus, User
from app.routes.documents import download_name, get_store

PDF_BYTES = b"%PDF-1.4\n% fake pdf body\n"


def test_download_name_is_safe():
    assert download_name("Rogers Reply", "pdf") == "Rogers Reply.pdf"
    assert download_name("../../etc/passwd\r\nX: y", "pdf") == "etc_passwd_X_ y.pdf"
    assert download_name("a.pdf", "pdf") == "a.pdf"
    assert download_name(None, "docx") == "document.docx"
    assert download_name("", None) == "document"


@pytest.fixture
async def env(kb_db, tmp_path):
    from app.auth import current_user

    maker = kb_db.maker
    case = Case(notice_number="2026-7", title="T")
    async with maker() as s:
        s.add(case)
        await s.commit()
    store = OriginalsStore(tmp_path / "originals")
    sha = store.save(PDF_BYTES)
    ok = Document(
        case_id=case.id, source_url="https://x.crtc.gc.ca/a.pdf", title="Rogers Reply",
        mime="application/pdf", sha256=sha, detected_type="pdf", status=DocumentStatus.embedded,
    )
    no_file = Document(
        case_id=case.id, source_url="https://x.crtc.gc.ca/b.pdf", title="Gone",
        mime="application/pdf", sha256="0" * 64, detected_type="pdf", status=DocumentStatus.embedded,
    )
    no_sha = Document(case_id=case.id, source_url="https://x.crtc.gc.ca/c.pdf", title="Blocked")
    async with maker() as s:
        s.add_all([ok, no_file, no_sha])
        await s.commit()

    async def _session():
        async with maker() as sess:
            yield sess

    user = User(id=uuid.uuid4(), google_sub="a", email="a@example.com")
    signed_in = {"on": True}

    def _user():
        if not signed_in["on"]:
            from fastapi import HTTPException

            raise HTTPException(401, "Not signed in")
        return user

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[current_user] = _user
    app.dependency_overrides[get_store] = lambda: store
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield SimpleNamespace(client=c, ok=ok, no_file=no_file, no_sha=no_sha, signed_in=signed_in)
    app.dependency_overrides.clear()


async def test_download_returns_original_as_attachment(env):
    r = await env.client.get(f"/documents/{env.ok.id}/download")
    assert r.status_code == 200
    assert r.content == PDF_BYTES
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"].startswith("attachment")
    assert "Rogers%20Reply.pdf" in r.headers["content-disposition"]  # RFC 5987 encoded
    assert r.headers["x-content-type-options"] == "nosniff"


async def test_missing_document_file_or_hash_is_404(env):
    for doc_id in (uuid.uuid4(), env.no_file.id, env.no_sha.id):
        assert (await env.client.get(f"/documents/{doc_id}/download")).status_code == 404


async def test_requires_sign_in(env):
    env.signed_in["on"] = False
    assert (await env.client.get(f"/documents/{env.ok.id}/download")).status_code == 401
