"""Embedder lock is released between batches so a chat query isn't stuck behind a sync."""

import asyncio
import threading
import time

import pytest

from app.ingest.embed import SentenceTransformerEmbedder


def _embedder(monkeypatch, batch=2, delay=0.05):
    monkeypatch.setenv("KB_EMBED_BATCH_SIZE", str(batch))
    from app.config import get_settings

    get_settings.cache_clear()
    e = SentenceTransformerEmbedder(model_name="fake", dim=3)
    get_settings.cache_clear()
    calls: list[list[str]] = []

    def fake_encode(texts):
        calls.append(list(texts))
        time.sleep(delay)
        return [[float(len(t)), 0.0, 0.0] for t in texts]

    monkeypatch.setattr(e, "_encode", fake_encode)
    return e, calls


async def test_batching_preserves_order(monkeypatch):
    e, calls = _embedder(monkeypatch, batch=3, delay=0)
    texts = ["a" * n for n in range(1, 11)]
    out = await e.embed_passages(texts)
    assert [v[0] for v in out] == [float(n) for n in range(1, 11)]
    assert [len(c) for c in calls] == [3, 3, 3, 1]
    assert await e.embed_passages([]) == []


async def test_query_gets_in_between_batches(monkeypatch):
    e, _ = _embedder(monkeypatch, batch=1, delay=0.1)
    bulk = asyncio.create_task(e.embed_passages([f"t{i}" for i in range(50)]))  # ~5 s
    await asyncio.sleep(0.25)
    t0 = time.perf_counter()
    vec = await e.embed_query("hello")
    elapsed = time.perf_counter() - t0
    assert elapsed < 0.5, elapsed
    assert len(vec) == 3
    assert not bulk.done()
    bulk.cancel()
    with pytest.raises(asyncio.CancelledError):
        await bulk


async def test_concurrent_first_calls_load_once(monkeypatch):
    monkeypatch.setenv("KB_EMBED_BATCH_SIZE", "2")
    e = SentenceTransformerEmbedder(model_name="fake", dim=3)
    loads = []

    class M:
        def encode(self, texts, **kw):
            return [[1.0, 0.0, 0.0] for _ in texts]

    def slow_load():
        loads.append(threading.get_ident())
        time.sleep(0.2)
        return M()

    monkeypatch.setattr(e, "_load", slow_load)
    await asyncio.gather(
        e.warmup(),
        e.warmup(),
        e.embed_passages(["x"]),
        e.embed_query("y"),
    )
    assert len(loads) == 1


def test_ensure_loaded_thread_safe(monkeypatch):
    e = SentenceTransformerEmbedder(model_name="fake", dim=3)
    loads = []
    monkeypatch.setattr(e, "_load", lambda: (loads.append(1), time.sleep(0.1), object())[2])
    ts = [threading.Thread(target=e.ensure_loaded) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(loads) == 1
