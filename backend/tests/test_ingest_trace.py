"""Per-document LangSmith spans: one per document a sync works on, with its outcome as tags."""

import pytest

from app.config import get_settings
from app.ingest import trace
from app.ingest.pipeline import sync_case_knowledge_base
from tests.fakes import fast_parse
from tests.test_pipeline_workers import three_zips  # noqa: F401  (fixture)


class FakeChild:
    def __init__(self, sink, **kw):
        self.kw, self.sink = kw, sink

    def end(self, *, outputs=None, error=None, end_time=None):
        self.kw |= {"outputs": outputs, "error": error}

    def post(self):
        self.sink.append(self.kw)


class FakeParent:
    def __init__(self):
        self.posted: list[dict] = []

    def create_child(self, **kw):
        return FakeChild(self.posted, **kw)


@pytest.fixture
def parent(monkeypatch):
    p = FakeParent()
    monkeypatch.setattr(trace, "get_current_run_tree", lambda: p)
    return p


@pytest.mark.parametrize("workers", [1, 2])
async def test_one_span_per_document(kb_db, make_deps, three_zips, parent, monkeypatch, workers):  # noqa: F811
    monkeypatch.setattr(get_settings(), "kb_ingest_workers", workers)
    case = await three_zips()
    await sync_case_knowledge_base(case.id, deps=make_deps(parse=fast_parse))
    spans = parent.posted
    assert len(spans) == 3  # the three ZIPs; their members are listed inside each span
    for s in spans:
        assert s["name"] == "ingest_document"
        assert "doc_status:embedded" in s["tags"] and "changed" in s["tags"]
        assert "case:2026-300" in s["tags"]
        assert s["outputs"]["members"]["counts"] == {"embedded": 2}
        assert s["error"] is None


async def test_failed_document_is_an_errored_span(kb_db, make_deps, three_zips, parent, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings(), "kb_ingest_workers", 1)
    case = await three_zips()

    async def broken_parse(path, kind):
        raise RuntimeError("boom")

    await sync_case_knowledge_base(case.id, deps=make_deps(parse=broken_parse))
    members = [m for s in parent.posted for m in s["outputs"]["members"]["not_embedded"]]
    assert members and all(m["reason_code"] == "internal_error" for m in members)
    assert all("members_incomplete" in s["tags"] for s in parent.posted)


async def test_no_parent_run_means_no_spans(kb_db, make_deps, three_zips, monkeypatch):  # noqa: F811
    monkeypatch.setattr(trace, "get_current_run_tree", lambda: None)
    called = []
    monkeypatch.setattr(trace.DocTracer, "emit", lambda *a, **k: called.append(a))
    case = await three_zips()
    await sync_case_knowledge_base(case.id, deps=make_deps(parse=fast_parse))
    assert called == []


async def test_a_broken_tracer_never_breaks_the_sync(kb_db, make_deps, three_zips, monkeypatch):  # noqa: F811
    class Exploding(FakeParent):
        def create_child(self, **kw):
            raise RuntimeError("langsmith down")

    monkeypatch.setattr(trace, "get_current_run_tree", lambda: Exploding())
    case = await three_zips()
    res = await sync_case_knowledge_base(case.id, deps=make_deps(parse=fast_parse))
    assert res["newly_embedded"] == 6
