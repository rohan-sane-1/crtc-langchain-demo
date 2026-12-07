import shutil
import sys
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[1]


def normalize_origin(value: str) -> str:
    """``http(s)://host[:port]`` only: no path, query, fragment or credentials; lower-cased."""
    v = value.strip()
    try:
        u = urlsplit(v)
        _ = u.port  # raises ValueError on a bad port
    except ValueError as e:
        raise ValueError(f"invalid origin {value!r}") from e
    if (
        u.scheme not in ("http", "https") or not u.hostname or u.username or u.password
        or u.path or u.query or u.fragment or v.endswith("/")
    ):
        raise ValueError(
            f"invalid origin {value!r}: use http(s)://host[:port] with no path or trailing slash"
        )
    return f"{u.scheme}://{u.netloc.lower()}"


def _tool_default(windows_path: str, which_name: str) -> str:
    """Default location of an optional external tool: on Windows only the usual Program Files .exe
    (if it exists; no PATH search, which also looks in the current directory and can return a
    .bat/.cmd), else whatever is on PATH (POSIX), else "" (tool not configured). Set the
    KB_*_PATH variable to use another location."""
    if sys.platform == "win32":
        p = Path(windows_path)
        return windows_path if p.is_absolute() and p.suffix.lower() == ".exe" and p.exists() else ""
    return shutil.which(which_name) or ""


class ToolSettings(BaseSettings):
    """Everything the document tools (parse worker, Tesseract, LibreOffice) need, and nothing
    that needs a secret or the database. The doctools container reads only this class
    (deploy-architecture 1.2); ``Settings`` inherits it, so the backend sees the same fields."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    crtc_max_document_bytes: int = Field(default=50 * 1024 * 1024, ge=1024)
    kb_parse_timeout_s: float = Field(default=90.0, gt=0)
    kb_parse_memory_mb: int = Field(default=1536, ge=64)
    # OCR (Tesseract) and legacy-format conversion (LibreOffice). Empty path = tool not installed.
    kb_tesseract_path: str = _tool_default(
        r"C:\Program Files\Tesseract-OCR\tesseract.exe", "tesseract"
    )
    kb_ocr_langs: str = "eng+fra"
    kb_ocr_min_page_chars: int = Field(default=25, ge=0)
    kb_ocr_page_timeout_s: float = Field(default=60.0, gt=0)
    kb_ocr_parse_timeout_s: float = Field(default=600.0, gt=0)
    kb_ocr_max_pages: int = Field(default=200, ge=1)
    kb_soffice_path: str = _tool_default(
        r"C:\Program Files\LibreOffice\program\soffice.exe", "soffice"
    )
    kb_convert_timeout_s: float = Field(default=120.0, gt=0)
    kb_convert_memory_mb: int = Field(default=2048, ge=64)
    kb_xlsx_max_rows: int = Field(default=50_000, ge=1)
    # LibreOffice converts hostile files with the user's rights: OFF until the operator opts in
    # (see docs/engineering/security-review-ingestion.md, H1).
    kb_libreoffice_enabled: bool = False

    # Doctools service side (app/doctools/main.py). Unused by the backend.
    doctools_socket: str = "/run/doctools/doctools.sock"
    doctools_max_concurrency: int = Field(default=2, ge=1)
    doctools_max_body_bytes: int = Field(default=0, ge=0)  # 0 = crtc_max_document_bytes

    @property
    def doctools_body_cap(self) -> int:
        return self.doctools_max_body_bytes or self.crtc_max_document_bytes


class Settings(ToolSettings):
    # LangSmith (read by the langsmith SDK directly from the environment in later phases)
    langsmith_api_key: str = ""
    langsmith_tracing: bool = False
    langsmith_endpoint: str = "https://api.smith.langchain.com"
    langsmith_agent_id: str = "langchain-rag-rca"
    langsmith_agent_environment: str = "local"
    # One `ingest_document` span per document a sync works on (child runs, not new traces).
    kb_trace_documents: bool = True

    # LLM / embeddings (used from Phase 3-4)
    google_api_key: str = ""
    llm_model: str = "gemini-3.5-flash"  # exact chat-model id from Google AI Studio
    # Tried in order if the primary model errors (503 "high demand" is common on new Flash models).
    llm_fallback_models: str = "gemini-3-flash-preview,gemini-3.1-flash-lite"
    # Per-call limits (decision 005). No SDK-internal retries: failover is ours (app/agent/breaker.py).
    # The SDK sends this as a server-side deadline (X-Server-Timeout), so it caps TOTAL generation:
    # keep it generous. Slow starts are caught by llm_first_chunk_timeout_s instead.
    llm_timeout_s: float = Field(default=60.0, gt=0)  # primary model, per call
    llm_fallback_timeout_s: float = Field(default=60.0, gt=0)  # fallback models, per call
    llm_first_chunk_timeout_s: float = Field(default=12.0, ge=0)  # no output by then -> next model; 0 = off
    llm_thinking_level: str = "low"  # Gemini 3+: minimal|low|medium|high; "" = don't send
    llm_max_output_tokens: int = Field(default=1200, ge=64)
    llm_breaker_s: float = Field(default=180.0, ge=0)  # skip a model this long after 503/429/timeout
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = 384

    # Database
    database_url: str = "postgresql+asyncpg://crtc:crtc@localhost:5433/crtc"

    # CRTC HTTP client / case list (Phase 2)
    crtc_list_url: str = "https://applications.crtc.gc.ca/portail-portal/eng/listes-lists/18/data"
    crtc_list_ttl_minutes: int = Field(default=60, ge=1)
    # The full list is ~18 MB today (it grows every year). Default leaves ~2x headroom.
    crtc_max_response_bytes: int = Field(default=40 * 1024 * 1024, ge=1024)
    crtc_connect_timeout_s: float = Field(default=10.0, gt=0)
    crtc_read_timeout_s: float = Field(default=60.0, gt=0)
    crtc_max_redirects: int = Field(default=3, ge=0, le=10)
    crtc_max_retries: int = Field(default=3, ge=0, le=6)
    # One request per interval across all callers. Slowed from 1.0 to 5.0 after Cloudflare errors;
    # 2.0 since 2026-12-01 (decision 006) to speed up DocWebBroker downloads. If 403/429s return,
    # go back to 5.0. The User-Agent below states the rate: keep the two in step.
    crtc_min_request_interval_s: float = Field(default=2.0, ge=0)
    crtc_user_agent: str = "crtc-copilot/0.1 (personal research tool; polite client; 1 req/2s)"

    # Knowledge-base sync (Phase 3)
    data_dir: Path = BACKEND_DIR / "data"  # git-ignored; originals live in data_dir/originals
    kb_max_upload_bytes: int = Field(default=200 * 1024 * 1024, ge=1024)  # one portal upload
    kb_max_zip_entries: int = Field(default=500, ge=1)
    kb_max_zip_uncompressed_bytes: int = Field(default=300 * 1024 * 1024, ge=1024)
    kb_max_zip_ratio: float = Field(default=100.0, gt=1)
    kb_max_zip_depth: int = Field(default=3, ge=1, le=10)
    # Skip even the listing request if this case was synced this recently (seconds).
    kb_recheck_min_interval_s: float = Field(default=300.0, ge=0)
    # The CRTC filings list for a case is fetched once and shared (check_kb_status + sync) for this long.
    crtc_record_cache_ttl_s: float = Field(default=300.0, ge=0)
    # Don't re-ask a host that blocked a document sooner than this (seconds).
    kb_blocked_retry_s: float = Field(default=24 * 3600.0, ge=0)
    # Comma-separated "host/path-prefix" entries a site owner has given WRITTEN permission to fetch
    # despite robots.txt. Unused in this project (we don't contact the CRTC): keep it empty, which
    # obeys robots.txt everywhere.
    # Only robots.txt is affected: Cloudflare challenges are never bypassed.
    kb_robots_exceptions: str = ""
    kb_embed_batch_size: int = Field(default=32, ge=1)
    kb_embed_warmup: bool = True  # load the embedding model in the background at startup
    kb_sync_rate_limit: int = Field(default=6, ge=1)  # POST /cases/{id}/sync per user per window
    kb_sync_rate_window_s: float = Field(default=600.0, gt=0)
    kb_max_concurrent_syncs: int = Field(default=1, ge=1)
    # Automatic freshness check when a chat opens a case (POST /cases/{id}/ensure-fresh).
    # Throttled per case (not per user: the cases are shared public data), plus a global cap
    # and a loose per-user backstop. Auto runs have their own concurrency slot so they never
    # starve the manual "Re-check now" button.
    kb_auto_sync_cooldown_s: float = Field(default=300.0, ge=0)  # min gap between auto syncs of a case
    kb_auto_sync_global_limit: int = Field(default=20, ge=1)  # auto syncs started per window, all users
    kb_auto_sync_user_limit: int = Field(default=60, ge=1)  # ensure-fresh calls per user per window
    kb_auto_sync_window_s: float = Field(default=600.0, gt=0)
    kb_max_concurrent_auto_syncs: int = Field(default=1, ge=1)
    # Within one sync: documents are still downloaded one at a time (the client's polite rate), but
    # up to this many already-fetched documents are parsed/OCR'd/embedded meanwhile. 1 = the old
    # fully sequential loop. The queue bounds how many fetched documents wait in memory.
    kb_ingest_workers: int = Field(default=2, ge=1, le=8)
    kb_ingest_queue_size: int = Field(default=2, ge=1, le=16)
    # Entries across ALL nesting levels of one top-level archive / one upload (security review H2).
    kb_max_zip_total_entries: int = Field(default=2000, ge=1)

    # Doctools container mode (deploy-architecture 1.2). Empty socket = local mode (tools spawned
    # here, KB_TESSERACT_PATH / KB_SOFFICE_PATH); set = container mode, nothing is ever spawned.
    kb_doctools_socket: str = ""
    kb_doctools_connect_timeout_s: float = Field(default=5.0, gt=0)
    kb_doctools_timeout_margin_s: float = Field(default=15.0, ge=0)
    kb_doctools_retries: int = Field(default=2, ge=0, le=10)
    kb_doctools_status_ttl_s: float = Field(default=60.0, ge=0)

    # Agent / chat (Phase 4)
    app_version: str = "0.1.0"
    agent_recursion_limit: int = Field(default=60, ge=5)
    max_question_chars: int = Field(default=2000, ge=1)
    chat_rate_limit: int = Field(default=20, ge=1)  # messages per user per window
    chat_rate_window_s: float = Field(default=600.0, gt=0)
    chat_turn_deadline_s: float = Field(default=90.0, gt=0)  # whole agent run per turn
    rogers_terms: str = "Rogers,Rogers Communications,Rogers Wireless"

    # Scheduled knowledge-base refresh
    refresh_cron_enabled: bool = False
    refresh_cron_schedule: str = "0 */6 * * *"
    refresh_case_scope: str = "chatted"  # "chatted" = cases referenced by at least one chat
    # A closed case nobody has a chat on is re-checked at most this often by the scheduled refresh
    # (its record rarely changes). Open and chatted cases are checked on every run.
    refresh_closed_recheck_s: float = Field(default=7 * 24 * 3600.0, ge=0)

    # Optional: POST a counts-only JSON alert here (https only) when a scheduled job exits non-zero.
    alert_webhook_url: str = ""

    # Auth
    google_client_id: str
    session_secret: str = Field(min_length=32)
    allowed_emails: str = ""
    frontend_origin: str = "http://localhost:3000"
    # Runtime list of allowed frontend origins (CORS + CSRF Origin check), comma-separated.
    # Empty = just FRONTEND_ORIGIN (default http://localhost:3000).
    frontend_origins: str = ""

    @model_validator(mode="after")
    def _check_origins(self) -> "Settings":
        self.frontend_origin = normalize_origin(self.frontend_origin)
        for o in self.frontend_origins.split(","):
            if o.strip():
                normalize_origin(o)
        return self

    @property
    def frontend_origin_list(self) -> list[str]:
        items = [normalize_origin(o) for o in self.frontend_origins.split(",") if o.strip()]
        return list(dict.fromkeys(items)) or [self.frontend_origin]

    @property
    def allowed_email_set(self) -> set[str]:
        return {e.strip().lower() for e in self.allowed_emails.split(",") if e.strip()}

    @property
    def rogers_term_list(self) -> list[str]:
        return [t.strip() for t in self.rogers_terms.split(",") if t.strip()]

    @property
    def checkpointer_url(self) -> str:
        """psycopg (not asyncpg) DSN for the LangGraph Postgres checkpointer."""
        return self.database_url.replace("+asyncpg", "", 1)

    @property
    def cookie_secure(self) -> bool:
        return all(o.startswith("https://") for o in self.frontend_origin_list)


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]


@lru_cache
def _tool_only_settings() -> ToolSettings:
    return ToolSettings()


_tool_only = False


def use_tool_settings_only(enabled: bool = True) -> None:
    """Called by the doctools service at startup: from then on the tool modules read
    ``ToolSettings`` and never construct ``Settings`` (which needs secrets)."""
    global _tool_only
    _tool_only = enabled


def get_tool_settings() -> ToolSettings:
    """Settings for tools.py / parse.py. In the backend (and tests) this is the same object as
    ``get_settings()``; in the doctools service it is a ``ToolSettings`` with no secrets."""
    return _tool_only_settings() if _tool_only else get_settings()
