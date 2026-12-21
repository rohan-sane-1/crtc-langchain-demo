"""Deploy hardening (security review): doctools hard deadline, hide_parameters (L5), robots
exception path boundaries (L6) and the runtime frontend-origin setting."""

import importlib

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import DBAPIError

from app.config import Settings, get_settings, normalize_origin
from app.crtc.client import _under_prefix
from app.ingest import doctools_client, parse
from app.ingest.parse import ParseFailed
from tests.test_doctools_client import container, good_status, route, txt  # noqa: F401

# --------------------------------------------------------------------------- doctools deadline


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_slow_doctools_is_cut_off_by_the_hard_deadline(container, txt, monkeypatch):  # noqa: F811
    """Doctools drips bytes forever (each gap is under the httpx read timeout). The caller must
    give up at its own deadline, not read to the end."""
    clock = FakeClock()
    monkeypatch.setattr(doctools_client, "_monotonic", clock)
    sent = []

    def drip():
        for i in range(1000):
            sent.append(i)
            clock.now += 10.0  # ten "seconds" per byte
            yield b" "

    rec = container(route(parse_reply=lambda r: httpx.Response(200, content=drip())))
    with pytest.raises(ParseFailed) as e:
        parse.parse_file(txt, "text")
    assert e.value.code == "timeout"
    # 90s local parse limit + margin = 105s: about 11 chunks, nowhere near 1000
    assert len(sent) < 30
    assert rec.calls.count("/v1/parse") == 1  # a timeout is never retried


def test_lying_status_cannot_extend_the_deadline(container, txt, monkeypatch):  # noqa: F811
    """doctools reports parse_timeout_s=1e9: the client uses min(reported, local)."""
    lying = good_status()
    lying["limits"]["parse_timeout_s"] = 1e9
    lying["limits"]["ocr_parse_timeout_s"] = 1e9
    lying["limits"]["convert_timeout_s"] = 1e9
    rec = container(route(status=lying))
    parse.parse_file(txt, "text")
    req = next(r for r in rec.requests if r.url.path == "/v1/parse")
    s = get_settings()
    assert req.extensions["timeout"]["read"] == s.kb_parse_timeout_s + s.kb_doctools_timeout_margin_s


def test_deadline_also_covers_retries(container, txt, monkeypatch):  # noqa: F811
    clock = FakeClock()
    monkeypatch.setattr(doctools_client, "_monotonic", clock)
    monkeypatch.setattr(doctools_client, "_sleep", lambda s: setattr(clock, "now", clock.now + 200))
    rec = container(route(parse_reply=httpx.Response(503)))
    with pytest.raises(ParseFailed) as e:
        parse.parse_file(txt, "text")
    assert e.value.code == "timeout"
    assert rec.calls.count("/v1/parse") == 1


# --------------------------------------------------------------------------- L5 hide_parameters


def test_engine_hides_bound_parameters():
    from app.db import engine

    assert engine.sync_engine.hide_parameters is True
    err = DBAPIError(
        "INSERT INTO t VALUES (%s)", ("SECRET-DOC-TEXT",), Exception("x"),
        hide_parameters=engine.sync_engine.hide_parameters,
    )
    assert "SECRET-DOC-TEXT" not in str(err)
    assert "hidden due to hide_parameters" in str(err)


def test_alembic_engine_hides_parameters():
    import pathlib

    src = (pathlib.Path(__file__).parents[1] / "alembic" / "env.py").read_text()
    assert "hide_parameters=True" in src


# --------------------------------------------------------------------------- L6 robots exceptions


@pytest.mark.parametrize(
    "target,exception,expected",
    [
        ("host/docwebbroker/opendocument.aspx", "host/docwebbroker/", True),
        ("host/docwebbroker/opendocument.aspx", "host/docwebbroker", True),
        ("host/docwebbroker", "host/docwebbroker/", True),
        ("host/docwebbroker/", "host/docwebbroker", True),
        ("host/docwebbrokerx", "host/docwebbroker/", False),
        ("host/docwebbrokerx/a", "host/docwebbroker", False),
        ("host/docwebbroker-old/a", "host/docwebbroker/", False),
        ("host/docwebbroker/opendocument.aspx", "host/docwebbroker/opendocument.aspx", True),
        ("host/docwebbroker/opendocument.aspxx", "host/docwebbroker/opendocument.aspx", False),
        ("host2/docwebbroker/a", "host/docwebbroker", False),
        ("host.evil/docwebbroker/a", "host/docwebbroker", False),
        ("host/other/a", "host/docwebbroker", False),
        ("host/docwebbroker/../admin", "host/docwebbroker", False),
        ("host/docwebbroker/%2e%2e/admin", "host/docwebbroker", False),
        ("host/docwebbroker%2f..%2fadmin", "host/docwebbroker", False),
        ("host/docwebbroker\\..\\admin", "host/docwebbroker", False),
        ("host//docwebbroker/a", "host/docwebbroker", True),
    ],
)
def test_robots_exception_matches_on_segment_boundaries(target, exception, expected):
    assert _under_prefix(target, exception) is expected


# --------------------------------------------------------------------------- CORS / origins


def _settings(monkeypatch, **env):
    for k in ("FRONTEND_ORIGIN", "FRONTEND_ORIGINS"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    return Settings()  # type: ignore[call-arg]


def test_origins_default_to_localhost_3000(monkeypatch):
    s = _settings(monkeypatch)
    assert s.frontend_origin_list == ["http://localhost:3000"]
    assert s.cookie_secure is False


def test_origins_from_runtime_setting(monkeypatch):
    s = _settings(
        monkeypatch, FRONTEND_ORIGINS="http://localhost:3100, https://App.Example.com ,http://localhost:3100"
    )
    assert s.frontend_origin_list == ["http://localhost:3100", "https://app.example.com"]
    assert s.cookie_secure is False
    assert _settings(monkeypatch, FRONTEND_ORIGINS="https://a.example.com").cookie_secure is True


@pytest.mark.parametrize(
    "bad",
    ["*", "localhost:3000", "ftp://x.example", "http://x.example/", "http://x.example/path",
     "http://u:p@x.example", "http://x.example?q=1", "http://x.example:99999", "https://"],
)
def test_bad_origins_are_rejected(monkeypatch, bad):
    with pytest.raises(ValueError):
        _settings(monkeypatch, FRONTEND_ORIGINS=f"http://localhost:3000,{bad}")
    with pytest.raises(ValueError):
        _settings(monkeypatch, FRONTEND_ORIGIN=bad)


def test_normalize_origin():
    assert normalize_origin("HTTP://Localhost:3100") == "http://localhost:3100"


async def test_cors_preflight_follows_the_setting(monkeypatch):
    monkeypatch.setenv("FRONTEND_ORIGINS", "http://localhost:3100")
    get_settings.cache_clear()
    try:
        from app import main

        main = importlib.reload(main)
        async with AsyncClient(transport=ASGITransport(app=main.app), base_url="http://t") as c:
            ok = await c.options(
                "/chats", headers={"Origin": "http://localhost:3100",
                                   "Access-Control-Request-Method": "POST"})
            assert ok.headers.get("access-control-allow-origin") == "http://localhost:3100"
            assert ok.headers.get("access-control-allow-credentials") == "true"
            no = await c.options(
                "/chats", headers={"Origin": "http://localhost:3000",
                                   "Access-Control-Request-Method": "POST"})
            assert "access-control-allow-origin" not in no.headers
            # the CSRF Origin check uses the same list
            bad = await c.post("/chats", headers={"Origin": "http://localhost:3000"})
            assert bad.status_code == 403
            good = await c.post("/chats", headers={"Origin": "http://localhost:3100"})
            assert good.status_code != 403
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
        from app import main as main2

        importlib.reload(main2)
