"""Knowledge-base sync: record listing -> diff -> download -> type-check -> parse -> chunk ->
embed -> one transaction per document.

Guarantees (each is covered by tests/test_pipeline.py unless noted):

* **Cheap when nothing changed.** Within ``kb_recheck_min_interval_s`` of the last sync, or
  when the record fingerprint is unchanged and no document needs a retry, the result is
  ``up_to_date`` with zero downloads and zero embeddings.
* **Incremental.** Only new/changed documents are fetched. An unchanged SHA-256 is never
  re-embedded; a changed document has its old chunks replaced atomically.
* **One transaction per document.** Chunks are written, and the document row finalised, in a
  single transaction. A failure rolls it back: no half-written chunks, and the previous
  chunks (if any) are left intact. The failure is then recorded on the document.
* **One sync per case at a time** (Postgres advisory lock): a second caller waits up to
  ``wait_s`` and then gets ``in_progress``.
* **Nothing is silently dropped.** Every document on the record ends in exactly one state:
  embedded / pending / failed (with reason) / skipped (with reason) / blocked (with reason).
* **Blocked means blocked.** robots.txt, 401/403/451, 429 and Cloudflare challenges are
  recorded (``blocked``) and not retried within the run; once a host blocks us in a run,
  its remaining documents are marked blocked without sending further requests.
* **Failures are isolated.** An unexpected exception in one document marks that document
  failed; the sync continues. Document text is never logged.
"""

import asyncio
import hashlib
import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import unquote, urlsplit

from langsmith import traceable
from sqlalchemy import delete, func, insert, select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.config import get_settings
from app.crtc import record_cache, records
from app.crtc.client import (
    CrtcClient,
    CrtcClientError,
    FetchBlocked,
    FetchFailed,
    ResponseTooLarge,
    configured_robots_exceptions,
    robots_exception_for,
)
from app.crtc.html import normalize_text
from app.ingest import filetype, tools
from app.ingest.archive import ArchiveLimits, MemberError, ReadBudget, SafeZip, UnsafeArchive
from app.ingest.chunk import ChunkOut, chunk_segments
from app.ingest.embed import Embedder
from app.ingest.parse import ParsedDocument, ParseFailed, parse_file_async, parse_legacy_file_async
from app.ingest.segments import build_segments
from app.ingest.status import Progress, coverage, progress_registry
from app.ingest.store import OriginalsStore
from app.ingest.trace import DocTracer
from app.models import Case, Chunk, Document, DocumentStatus

log = logging.getLogger(__name__)

LOCK_NAMESPACE = 0x43525443  # "CRTC": first key of the two-int4 advisory lock
# Reasons that will not change by retrying the same bytes. Anything else failed->retryable.
PERMANENT_FAILURES = frozenset(
    {
        "needs_ocr",
        "encrypted",
        "malformed",
        "type_mismatch",
        "unsafe_archive",
        "too_many_pages",
        "too_much_text",
        "too_large",
        "empty",
        "not_found",
        "timeout",
        "crashed",
        "out_of_memory",
        "not_an_archive",
        "password_protected",
        "corrupt_member",
        "unsafe_member",
        "member_too_large",
        "nesting_too_deep",
        # OCR / conversion outcomes only change when a tool is installed (which bumps the revision
        # suffix and so triggers a reprocess), not by asking again.
        "ocr_limit",
        "ocr_empty",
        "ocr_failed",
        "conversion_failed",
        "conversion_timeout",
    }
)

MIN_TEXT_CHARS = 50  # a document with less usable text than this is "empty", never embedded

ParseFn = Callable[[Path, str], Awaitable[ParsedDocument]]


class CaseNotFound(Exception):
    pass


REASON_TEXT = {
    "needs_ocr": "no text layer; install Tesseract to read scanned pages",
    "ocr_limit": "scanned pages exceed the OCR cap",
    "ocr_empty": "OCR found no text",
    "ocr_failed": "OCR could not read the pages",
    "needs_libreoffice": "install LibreOffice to read legacy .doc/.xls/.ppt/OpenDocument files",
    "conversion_failed": "LibreOffice could not convert this file",
    "conversion_timeout": "LibreOffice conversion timed out",
    "encrypted": "password-protected",
    "malformed": "the file is corrupt or could not be read",
    "timeout": "the parser timed out",
    "crashed": "the parser crashed on this file",
    "out_of_memory": "the parser ran out of memory",
    "too_many_pages": "too many pages",
    "too_much_text": "too much text",
    "too_large": "file too large",
    "empty": "no text found",
    "sandbox_unavailable": "the parsing sandbox could not be started",
    # Container mode, doctools not reachable/busy: NOT in PERMANENT_FAILURES, so retried next sync.
    "doctools_unavailable": "the document-tools service was unreachable; will retry",
    "doctools_busy": "the document-tools service was busy; will retry",
    "parser_unavailable": "a parser library is missing on the server (not a problem with the file)",
    "os_junk": "operating-system metadata file",
    "password_protected": "password-protected",
    "corrupt_member": "this file inside the archive is corrupt",
    "unsafe_member": "inflates past the size/ratio cap",
    "member_too_large": "file larger than the per-document limit",
    "nesting_too_deep": "archive nested deeper than 3 levels",
}

# Bump when the type rules / parsers change so already-failed or skipped documents are looked at
# again, once per case (stored as a suffix of Case.record_fingerprint).
INGEST_REVISION = 3


def revision_suffix() -> str:
    """`#r3` plus `o` when Tesseract works and `l` when LibreOffice works, so installing either
    tool changes the suffix and triggers the once-per-case reprocess. Probes are cached."""
    return (
        f"#r{INGEST_REVISION}"
        f"{'o' if tools.ocr_available() else ''}{'l' if tools.libreoffice_available() else ''}"
    )


def rules_stale(case: Case) -> bool:
    return not (case.record_fingerprint or "").endswith(revision_suffix())


def embedded_stale(d: Document) -> bool:
    """An embedded document a reprocess should look at again: made under older ingest rules, or
    missing the text of scanned pages that OCR (now) may be able to read."""
    if d.status != DocumentStatus.embedded or d.kind == "archive" or d.expected_members is not None:
        return False
    return d.ingest_revision != INGEST_REVISION or (d.pages_needing_ocr or 0) > 0


# Skips that re-evaluating can never change; everything else is retried by a reprocess run.
STATIC_SKIPS = frozenset(
    {"duplicate_format", "os_junk", "encrypted_member", "member_too_large", "password_protected"}
)

_PAGES_RE = re.compile(r"(\d+) page")


def parse_reason(code: str, detail: str = "", kind: str | None = None) -> str:
    """Stored reason for a failure code. `detail` is the parser's "N page(s)"; `kind` the format."""
    if code == "needs_ocr" and kind == filetype.IMAGE:
        return "needs_ocr: image; install Tesseract"
    m = _PAGES_RE.search(detail or "")
    n = m.group(1) if m else None
    if code == "ocr_limit" and n:
        return f"ocr_limit: {n} scanned pages exceed the OCR cap"
    if code == "ocr_empty" and n:
        return f"ocr_empty: OCR found no text on {n} page(s)"
    if code == "ocr_failed" and n:
        return f"ocr_failed: OCR could not read {n} page(s)"
    return f"{code}: {REASON_TEXT[code]}" if code in REASON_TEXT else code


def parse_outcome(e: ParseFailed, kind: str) -> tuple[DocumentStatus, str]:
    """Status and stored reason for a failed parse. A missing tool for something we merely cannot
    read yet (an image, a legacy file) is a skip; a document that should have text is a failure."""
    skipped = e.code == "needs_libreoffice" or (e.code == "needs_ocr" and kind == filetype.IMAGE)
    return (
        DocumentStatus.skipped if skipped else DocumentStatus.failed,
        parse_reason(e.code, e.detail, kind),
    )


def error_code(error: str | None) -> str:
    return (error or "").split(":", 1)[0].strip()


def is_retryable(error: str | None) -> bool:
    return error_code(error) not in PERMANENT_FAILURES


@dataclass
class Deps:
    engine: AsyncEngine
    session_factory: async_sessionmaker[AsyncSession]
    client: CrtcClient
    embedder: Embedder
    store: OriginalsStore
    parse: ParseFn = parse_file_async
    parse_legacy: ParseFn = parse_legacy_file_async  # (path, "docx"|"xlsx"|"pptx") via LibreOffice
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)


_default_embedder: Embedder | None = None


def get_default_embedder() -> Embedder:
    """The process-wide embedder (shared by sync and chat search; also what startup warms)."""
    from app.ingest.embed import SentenceTransformerEmbedder

    global _default_embedder
    if _default_embedder is None:
        _default_embedder = SentenceTransformerEmbedder()
    return _default_embedder


def default_deps() -> Deps:
    from app.crtc.cases import get_default_client
    from app.db import SessionLocal, engine

    _embedder = get_default_embedder()
    return Deps(
        engine=engine,
        session_factory=SessionLocal,
        client=get_default_client(),
        embedder=_embedder,
        store=OriginalsStore(),
    )


# --------------------------------------------------------------------------- advisory lock


class AdvisoryLock:
    """Session-level Postgres advisory lock (two int4 keys) held on a dedicated connection."""

    def __init__(self, engine: AsyncEngine, key_a: int, key_b: int) -> None:
        self._engine = engine
        self._keys = {"a": key_a, "b": key_b}
        self._conn = None

    async def acquire(self, wait_s: float = 0.0) -> bool:
        conn = await self._engine.connect()
        await conn.execution_options(isolation_level="AUTOCOMMIT")
        loop = asyncio.get_running_loop()
        deadline = loop.time() + max(0.0, wait_s)
        try:
            while True:
                got = (
                    await conn.execute(text("SELECT pg_try_advisory_lock(:a, :b)"), self._keys)
                ).scalar()
                if got:
                    self._conn = conn
                    return True
                if loop.time() >= deadline:
                    await conn.close()
                    return False
                await asyncio.sleep(0.2)
        except BaseException:
            await conn.invalidate()  # drops the DB session, and with it any lock we may hold
            raise

    async def release(self) -> None:
        conn, self._conn = self._conn, None
        if conn is None:
            return
        try:
            await conn.execute(text("SELECT pg_advisory_unlock(:a, :b)"), self._keys)
            await conn.close()
        except Exception:  # noqa: BLE001 - a broken connection must not leak the lock
            await conn.invalidate()


class CaseLock(AdvisoryLock):
    """One sync per case at a time."""

    def __init__(self, engine: AsyncEngine, case_id: uuid.UUID) -> None:
        super().__init__(
            engine, LOCK_NAMESPACE, int.from_bytes(case_id.bytes[:4], "big", signed=True)
        )


REFRESH_LOCK_KEYS = (0x52465348, 0)  # "RFSH": one scheduled refresh job at a time, on any host


class RefreshLock(AdvisoryLock):
    def __init__(self, engine: AsyncEngine) -> None:
        super().__init__(engine, *REFRESH_LOCK_KEYS)


# --------------------------------------------------------------------------- run context


@dataclass
class Run:
    deps: Deps
    case_id: uuid.UUID
    now: datetime
    progress: Progress
    listing: dict[str, records.RecordDoc] = field(default_factory=dict)
    blocked_hosts: dict[str, str] = field(default_factory=dict)  # host -> reason (this run only)
    reprocess: bool = False  # re-evaluate failed/skipped documents (the ingest rules changed)
    newly_embedded: int = 0
    unchanged: int = 0
    reused_copies: int = 0  # files taken from another case's download instead of the CRTC


def _s():
    return get_settings()


# --------------------------------------------------------------------------- db helpers


async def _mark(
    run: Run,
    doc_id: uuid.UUID,
    status: DocumentStatus,
    error: str | None = None,
    **fields,
) -> None:
    async with run.deps.session_factory() as s, s.begin():
        await s.execute(
            update(Document)
            .where(Document.id == doc_id)
            .values(status=status, error=error, attempted_at=run.now, **fields)
        )


async def _write_chunks(
    session: AsyncSession,
    doc_id: uuid.UUID,
    case_id: uuid.UUID,
    chunks: list[ChunkOut],
    vectors: list[list[float]],
) -> None:
    await session.execute(delete(Chunk).where(Chunk.document_id == doc_id))
    rows = [
        {
            "document_id": doc_id,
            "case_id": case_id,
            "para_start": c.para_start,
            "para_end": c.para_end,
            "page": c.page,
            "text": c.text,
            "page_end": c.page_end,
            "para_label_start": c.para_label_start,
            "para_label_end": c.para_label_end,
            "ordinal_start": c.ordinal_start,
            "ordinal_end": c.ordinal_end,
            "page_pos_start": c.page_pos_start,
            "page_pos_end": c.page_pos_end,
            "sheet": c.sheet,
            "row_start": c.row_start,
            "row_end": c.row_end,
            "source": c.source,
            "ocr_confidence": c.ocr_confidence,
            "embedding": v,
        }
        for c, v in zip(chunks, vectors, strict=True)
    ]
    for i in range(0, len(rows), 200):
        await session.execute(insert(Chunk), rows[i : i + 200])


async def _commit_embedded(
    run: Run,
    doc: Document,
    chunks: list[ChunkOut],
    vectors: list[list[float]],
    **fields,
) -> None:
    """The one-transaction-per-document write: chunks + document row, atomically."""
    async with run.deps.session_factory() as s, s.begin():
        await _write_chunks(s, doc.id, doc.case_id, chunks, vectors)
        await s.execute(
            update(Document)
            .where(Document.id == doc.id)
            .values(
                status=DocumentStatus.embedded,
                error=None,
                attempted_at=run.now,
                fetched_at=run.now,
                **fields,
            )
        )


async def _has_chunks(deps: Deps, doc_id: uuid.UUID) -> bool:
    async with deps.session_factory() as s:
        n = await s.scalar(select(func.count()).select_from(Chunk).where(Chunk.document_id == doc_id))
    return bool(n)


# --------------------------------------------------------------------------- one document


def _display_title(name: str) -> str:
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    if "." in base:
        base = base.rsplit(".", 1)[0]
    return (" ".join(normalize_text(base).split()) or "Document")[:300]


def member_url(parent_url: str, name: str, dup_index: int = 1) -> str:
    """Stable identity of an archive member. Unique names keep the historical `#m=<hash>` form;
    repeats of a name get `~2`, `~3`; a member of a nested ZIP hangs off its container's URL."""
    h = hashlib.sha1(name.encode("utf-8", "replace"), usedforsecurity=False).hexdigest()[:16]
    sep = "/m=" if "#" in parent_url else "#m="
    return f"{parent_url}{sep}{h}" + (f"~{dup_index}" if dup_index > 1 else "")


async def _ingest_bytes(
    run: Run,
    doc: Document,
    data: bytes,
    *,
    claimed: str | None,
    signature: str | None = None,
    allow_archive: bool = False,
) -> None:
    """Type-check, store, parse, chunk, embed and commit `data` as the content of `doc`."""
    deps = run.deps
    detected = filetype.detect_type(data)
    sig = {"source_signature": signature} if signature is not None else {}
    meta = {"mime": detected.mime, "detected_type": detected.type, "bytes": len(data)}

    mismatch = filetype.check_type(detected, claimed)
    if mismatch:
        await _mark(run, doc.id, DocumentStatus.failed, mismatch, **meta)
        return
    if detected.type == filetype.ZIP and not allow_archive:
        sha = deps.store.save(data)  # kept, so a later reprocess can re-evaluate without a download
        await _mark(
            run, doc.id, DocumentStatus.skipped, "nested_archive: not extracted", sha256=sha, **meta
        )
        return
    # Legacy Office/OpenDocument files are converted to the modern format by LibreOffice first;
    # an OLE/ODF file of a kind we cannot name (.msg, installers, ...) stays unsupported.
    legacy_target: str | None = None
    if detected.type == filetype.OLE:
        legacy_target = filetype.ole_kind(data)
    elif detected.type == filetype.ODF:
        legacy_target = filetype.odf_kind(data)
    if legacy_target is None and detected.type not in filetype.PARSEABLE:
        sha = deps.store.save(data)
        await _mark(
            run, doc.id, DocumentStatus.skipped, f"unsupported_type: {detected.type}",
            sha256=sha, **meta,
        )
        return

    sha = deps.store.save(data)
    same_bytes = doc.sha256 == sha and doc.status in (DocumentStatus.pending, DocumentStatus.embedded)
    if (
        same_bytes
        and doc.ingest_revision == INGEST_REVISION
        and not doc.pages_needing_ocr
        and await _has_chunks(deps, doc.id)
    ):  # nothing to re-embed
        run.unchanged += 1
        await _mark(run, doc.id, DocumentStatus.embedded, None, fetched_at=run.now, **sig)
        return

    path = deps.store.path_for(sha)
    try:
        if legacy_target:
            parsed = await deps.parse_legacy(path, legacy_target)
        else:
            parsed = await deps.parse(path, detected.type)
    except ParseFailed as e:
        status, error = parse_outcome(e, detected.type)
        await _mark(run, doc.id, status, error, sha256=sha, **meta)
        return
    segments, numbering = build_segments(parsed.blocks)
    if sum(len(s.text) for s in segments) < MIN_TEXT_CHARS:
        if parsed.pages_needing_ocr:  # unread scanned pages explain the lack of text: say so
            note_text = " ".join(parsed.notes)
            if "page cap" in note_text or "time budget" in note_text:
                code = "ocr_limit"
            elif "tesseract unavailable" in note_text or not note_text:
                code = "needs_ocr"
            else:
                code = "ocr_failed"
            reason = parse_reason(code, f"{parsed.pages_needing_ocr} page(s)", detected.type)
        else:
            reason = parse_reason("empty")
        await _mark(run, doc.id, DocumentStatus.failed, reason, sha256=sha, **meta)
        return
    chunks = chunk_segments(segments, numbering)
    vectors = await deps.embedder.embed_passages([c.text for c in chunks])
    if len(vectors) != len(chunks) or any(len(v) != deps.embedder.dim for v in vectors):
        raise RuntimeError("embedder returned unexpected vectors")

    # Pages that could not be read (no Tesseract, cap, time budget) stay visible: the document is
    # searchable for its text pages, but it is reported as incomplete until a reprocess fixes it.
    note = "; ".join(parsed.notes)[:500] or None
    await _commit_embedded(
        run,
        doc,
        chunks,
        vectors,
        sha256=sha,
        n_paragraphs=len(segments),
        n_segments=len(segments),
        numbering=numbering,
        note=note,
        ocr_pages=parsed.ocr_pages,
        pages_needing_ocr=parsed.pages_needing_ocr,
        ocr_confidence=parsed.ocr_confidence,
        ingest_revision=INGEST_REVISION,
        **meta,
        **sig,
    )
    run.newly_embedded += 1


async def _copy_from_other_case(run: Run, doc: Document, signature: str | None) -> bytes | None:
    """The same URL already downloaded and embedded for another case: its stored bytes, so the
    CRTC is not asked for the file again. A document is stored per case and a filing can be on
    many cases' records (decision 001: 814 shared URLs, up to 57 cases each).

    Only an `embedded` copy counts: its bytes passed the type check and parsed. When the listing
    gives a change signature, the copy must carry the same one."""
    if doc.sha256:
        return None  # this case already had a copy: a change or retry decides, not a neighbour
    query = select(Document.sha256).where(
        Document.source_url == doc.source_url,
        Document.case_id != doc.case_id,
        Document.status == DocumentStatus.embedded,
        Document.sha256.is_not(None),
    )
    if signature:
        query = query.where(Document.source_signature == signature)
    async with run.deps.session_factory() as sess:
        shas = (await sess.scalars(query.order_by(Document.fetched_at.desc().nulls_last()).limit(3))).all()
    store = run.deps.store
    sha = next((s for s in shas if s and store.has(s)), None)
    if sha is None:
        return None
    data = store.read(sha)
    if hashlib.sha256(data).hexdigest() != sha:
        return None  # the stored file is damaged: download it instead
    run.reused_copies += 1
    log.info("reused stored copy of %s from another case", urlsplit(doc.source_url).path)
    return data


def _blocked_message(e: FetchBlocked) -> str:
    if e.reason == "robots_disallowed":
        rule = getattr(e, "rule", None)
        return f"robots_disallowed: robots.txt disallows this path{f' ({rule})' if rule else ''}"
    return f"{e.reason}: HTTP {e.status_code}" if e.status_code else e.reason


async def _download(run: Run, doc: Document):
    """GET the document, or record why not. Returns the FetchResult or None."""
    host = (urlsplit(doc.source_url).hostname or "").lower()
    if host in run.blocked_hosts:  # already refused this run: don't ask again
        await _mark(
            run,
            doc.id,
            DocumentStatus.blocked,
            f"{run.blocked_hosts[host]}: host refused earlier in this sync; not retried",
        )
        return None
    try:
        return await run.deps.client.fetch_document(doc.source_url)
    except FetchBlocked as e:
        if e.reason != "robots_disallowed":
            run.blocked_hosts[host] = e.reason  # 403/429/challenge: stop asking this host this run
        await _mark(run, doc.id, DocumentStatus.blocked, _blocked_message(e))
    except ResponseTooLarge:
        await _mark(run, doc.id, DocumentStatus.failed, "too_large: over the download size cap")
    except FetchFailed as e:
        if e.status_code in (404, 410):
            await _mark(run, doc.id, DocumentStatus.failed, f"not_found: HTTP {e.status_code}")
        elif str(e).startswith("truncated"):  # cut-off body: retryable, and never parsed
            await _mark(run, doc.id, DocumentStatus.failed, f"fetch_failed: {e}")
        else:
            code = f"HTTP {e.status_code}" if e.status_code else "network error"
            await _mark(run, doc.id, DocumentStatus.failed, f"fetch_failed: {code}")
    except CrtcClientError as e:
        await _mark(run, doc.id, DocumentStatus.failed, f"fetch_failed: {type(e).__name__}")
    return None


Job = Callable[[], Awaitable[None]]


async def _process_plain(run: Run, doc: Document) -> None:
    job = await _prepare_plain(run, doc)
    if job is not None:
        await job()


async def _prepare_plain(run: Run, doc: Document) -> Job | None:
    """The network half of a plain document: get its bytes (from the store when a re-parse needs
    no download). Returns the processing half to run, or None when there is nothing to process
    (the reason is already recorded)."""
    rd = run.listing.get(doc.source_url)
    signature = rd.signature if rd else None
    # Re-parsing a document we already hold (retry after a parse/embed failure) needs no download.
    retry_known = (
        doc.status in (DocumentStatus.failed, DocumentStatus.skipped)
        and (is_retryable(doc.error) or run.reprocess)
    ) or (run.reprocess and embedded_stale(doc))
    if (
        doc.sha256
        and retry_known
        and run.deps.store.has(doc.sha256)
        and not (signature and signature != doc.source_signature)
    ):
        stored = run.deps.store.read(doc.sha256)
        return lambda: _ingest_bytes(run, doc, stored, claimed=None)
    shared = await _copy_from_other_case(run, doc, signature)
    if shared is not None:
        return lambda: _ingest_bytes(run, doc, shared, claimed=None, signature=signature)
    resp = await _download(run, doc)
    if resp is None:
        return None
    claimed = filetype.claimed_type(doc.source_url, resp.content_type)
    return lambda: _ingest_bytes(run, doc, resp.content, claimed=claimed, signature=signature)


def _archive_label(url: str) -> str:
    """Display name of a top-level archive: the file name in its URL."""
    base = unquote(urlsplit(url).path.rsplit("/", 1)[-1])
    return (base or "archive")[:200]


def _archive_limits() -> ArchiveLimits:
    s = _s()
    return ArchiveLimits(
        max_entries=s.kb_max_zip_entries,
        max_total_bytes=s.kb_max_zip_uncompressed_bytes,
        max_member_bytes=s.crtc_max_document_bytes,
        max_ratio=s.kb_max_zip_ratio,
        max_total_entries=s.kb_max_zip_total_entries,
    )


def skip_outcome(code: str) -> tuple[DocumentStatus, str]:
    """Status and stored reason for a member that is not processed (Entry.skip_reason)."""
    if code == "os_junk":
        return DocumentStatus.skipped, parse_reason(code)
    return DocumentStatus.failed, parse_reason(code)  # password_protected, member_too_large


def _member_needs_retry(d: Document, run: Run) -> bool:
    return (
        d.status == DocumentStatus.pending
        or (d.status == DocumentStatus.failed and is_retryable(d.error))
        or (
            run.reprocess
            and d.status in (DocumentStatus.failed, DocumentStatus.skipped)
            and error_code(d.error) not in STATIC_SKIPS
        )
        or (run.reprocess and embedded_stale(d))
    )


@dataclass
class _ExpandCtx:
    """State shared by every level of one archive's expansion."""

    limits: ArchiveLimits
    budget: ReadBudget  # one inflate allowance for the archive and everything nested in it
    existing: dict[str, Document]  # rows already stored under this archive, any depth, by URL
    seen: set[str] = field(default_factory=set)  # URLs still present in the archive


async def _set_fields(run: Run, doc_id: uuid.UUID, **fields) -> None:
    async with run.deps.session_factory() as s, s.begin():
        await s.execute(update(Document).where(Document.id == doc_id).values(**fields))


async def _process_archive(run: Run, doc: Document) -> None:
    job = await _prepare_archive(run, doc)
    if job is not None:
        await job()


async def _prepare_archive(run: Run, doc: Document) -> Job | None:
    """The network half of an archive: the unchanged stored copy, or a type-checked download.
    Returns the expansion to run, or None (the reason is already recorded)."""
    deps = run.deps
    rd = run.listing.get(doc.source_url)
    data: bytes | None = None
    if (  # unchanged archive we already hold: no need to download it again
        doc.sha256
        and doc.status == DocumentStatus.embedded
        and rd
        and rd.signature
        and rd.signature == doc.source_signature
        and deps.store.has(doc.sha256)
    ):
        data = deps.store.read(doc.sha256)
    else:
        resp = await _download(run, doc)
        if resp is None:
            return None
        data = resp.content
        detected = filetype.detect_type(data)
        mismatch = filetype.check_type(
            detected, filetype.claimed_type(doc.source_url, resp.content_type)
        )
        if mismatch:
            await _mark(run, doc.id, DocumentStatus.failed, mismatch, bytes=len(data))
            return None
    return lambda: _expand_archive(run, doc, data, rd)


async def _expand_archive(
    run: Run, doc: Document, data: bytes, rd: records.RecordDoc | None
) -> None:
    """The processing half of an archive: store it, expand every member, reconcile."""
    deps = run.deps
    detected = filetype.detect_type(data)
    if detected.type != filetype.ZIP:
        await _mark(run, doc.id, DocumentStatus.failed, "not_an_archive: not a ZIP file")
        return
    sha = deps.store.save(data)

    async with deps.session_factory() as sess:
        prefix = doc.source_url + "#m="
        existing = {
            d.source_url: d
            for d in await sess.scalars(
                select(Document).where(
                    Document.case_id == doc.case_id, Document.source_url.startswith(prefix, autoescape=True)
                )
            )
        }
    ctx = _ExpandCtx(_archive_limits(), ReadBudget(), existing)
    try:
        n = await _expand(run, doc, data, 1, ctx, _archive_label(doc.source_url))
    except UnsafeArchive as e:
        await _mark(run, doc.id, DocumentStatus.failed, f"unsafe_archive: {e.reason}", sha256=sha)
        return

    gone = [d.id for u, d in existing.items() if u not in ctx.seen]
    if gone:
        async with deps.session_factory() as sess, sess.begin():
            await sess.execute(delete(Document).where(Document.id.in_(gone)))
    await _mark(
        run,
        doc.id,
        DocumentStatus.embedded,
        None,
        sha256=sha,
        bytes=len(data),
        mime=detected.mime,
        detected_type=detected.type,
        fetched_at=run.now,
        note=f"archive with {n} file{'s' if n != 1 else ''}",
        source_signature=rd.signature if rd else None,
    )


async def _expand(
    run: Run, container: Document, data: bytes, depth: int, ctx: _ExpandCtx, path: str
) -> int:
    """Give every file entry of the ZIP `data` a child row of `container` (junk, damaged and
    refused members included) and process the ones that can be. `depth` is the depth of the
    children (1 = members of a top-level ZIP). Raises UnsafeArchive if the ZIP as a whole is
    refused. Returns the number of file entries."""
    zf = await asyncio.to_thread(SafeZip, data, ctx.limits, ctx.budget)
    try:
        await _set_fields(run, container.id, expected_members=zf.expected_members)
        for entry in zf.entries:
            await _expand_entry(run, container, zf, entry, depth, ctx, path)
    finally:
        zf.close()
    async with run.deps.session_factory() as s:
        children = await s.scalar(
            select(func.count()).select_from(Document).where(Document.parent_id == container.id)
        )
    if children != zf.expected_members:
        log.warning(
            "archive children do not match its entries: %s rows for %d entries",
            children, zf.expected_members,
        )
    return len(zf.entries)


async def _expand_entry(
    run: Run, container: Document, zf: SafeZip, entry, depth: int, ctx: _ExpandCtx, path: str
) -> None:
    url = member_url(container.source_url, entry.name, entry.dup_index)
    ctx.seen.add(url)
    mpath = f"{path}/{entry.name}"
    sig = f"{entry.crc:08x}:{entry.size}"
    row = ctx.existing.get(url)
    if row is None:
        row = await _create_member(run, container, url, entry.name, mpath, depth)
        ctx.existing[url] = row
    elif (row.parent_id, row.member_path, row.archive_depth) != (container.id, mpath, depth):
        await _set_fields(
            run, row.id, parent_id=container.id, member_path=mpath, archive_depth=depth
        )

    if entry.skip_reason:
        status, error = skip_outcome(entry.skip_reason)
        await _mark(run, row.id, status, error, source_signature=sig)
        return
    same = row.source_signature == sig
    if same and row.status == DocumentStatus.embedded:
        if row.expected_members is None:
            if not (run.reprocess and embedded_stale(row)):
                return
            # else: made under older rules, or pages still need OCR: read it from the archive again
        else:
            # An unchanged nested ZIP: its children stay, unless one of them needs another try.
            below = [d for u, d in ctx.existing.items() if u.startswith(url + "/m=")]
            ctx.seen.update(d.source_url for d in below)
            if not any(_member_needs_retry(d, run) for d in below):
                return
    elif (
        same
        and row.status in (DocumentStatus.failed, DocumentStatus.skipped)
        and not is_retryable(row.error)
        and not (run.reprocess and error_code(row.error) not in STATIC_SKIPS)
    ):
        return
    run.progress.current = row.title
    try:
        member = await asyncio.to_thread(zf.read, entry)
    except MemberError as e:
        # One damaged or lying file costs only itself; the rest of the archive is processed.
        await _mark(
            run, row.id, DocumentStatus.failed, parse_reason(e.code), source_signature=sig,
            expected_members=None,  # a former container's children are gone: nothing to reconcile
        )
        return
    claimed = filetype.claimed_type("", None, entry.name)
    if filetype.detect_type(member).type == filetype.ZIP:
        await _guarded(
            run, row, _expand_nested, member, claimed=claimed, depth=depth, ctx=ctx, path=mpath, sig=sig
        )
        return
    await _guarded(run, row, _ingest_bytes, member, claimed=claimed, signature=sig)


async def _expand_nested(
    run: Run, doc: Document, member: bytes, *, claimed: str | None, depth: int,
    ctx: _ExpandCtx, path: str, sig: str,
) -> None:
    """A member that is itself a ZIP: a container row whose children are expanded in turn."""
    detected = filetype.detect_type(member)
    meta = {"mime": detected.mime, "detected_type": detected.type, "bytes": len(member)}
    mismatch = filetype.check_type(detected, claimed)
    if mismatch:
        await _mark(
            run, doc.id, DocumentStatus.failed, mismatch, source_signature=sig,
            expected_members=None, **meta,
        )
        return
    sha = run.deps.store.save(member)  # kept, so a reprocess needs no download
    if depth >= _s().kb_max_zip_depth:
        await _mark(
            run, doc.id, DocumentStatus.failed, parse_reason("nesting_too_deep"),
            sha256=sha, source_signature=sig, expected_members=None, **meta,
        )
        return
    try:
        n = await _expand(run, doc, member, depth + 1, ctx, path)
    except UnsafeArchive as e:
        await _mark(
            run, doc.id, DocumentStatus.failed, f"unsafe_archive: {e.reason}",
            sha256=sha, source_signature=sig, expected_members=None, **meta,
        )
        return
    await _mark(
        run, doc.id, DocumentStatus.embedded, None, sha256=sha, source_signature=sig,
        fetched_at=run.now, note=f"archive with {n} file{'s' if n != 1 else ''}", **meta,
    )


async def _create_member(
    run: Run, container: Document, url: str, name: str, member_path: str, depth: int
) -> Document:
    row = Document(
        case_id=container.case_id,
        source_url=url,
        title=_display_title(name),
        filer=container.filer,
        filed_date=container.filed_date,
        kind="archive_member",
        status=DocumentStatus.pending,
        parent_id=container.id,
        member_path=member_path,
        archive_depth=depth,
    )
    async with run.deps.session_factory() as s, s.begin():
        s.add(row)
    return row


async def _guarded(run: Run, doc: Document, fn, *args, **kw) -> None:
    """Run one document's work; any unexpected error costs that document, never the sync."""
    try:
        await fn(run, doc, *args, **kw)
    except asyncio.CancelledError:
        raise
    except Exception as e:
        log.exception("document processing failed (%s)", type(e).__name__)  # no document text
        try:
            await _mark(run, doc.id, DocumentStatus.failed, f"internal_error: {type(e).__name__}")
        except Exception:
            log.exception("could not record failure")


async def _process(run: Run, doc: Document) -> None:
    run.progress.current = doc.title
    await _guarded(run, doc, _process_archive if doc.kind == "archive" else _process_plain)


async def _prepare(run: Run, doc: Document) -> Job | None:
    """The network half, guarded like `_guarded`: an unexpected error costs this document only."""
    job: Job | None = None

    async def fetch(r: Run, d: Document) -> None:
        nonlocal job
        job = await (_prepare_archive if d.kind == "archive" else _prepare_plain)(r, d)

    await _guarded(run, doc, fetch)
    return job


async def _load_doc(run: Run, doc_id: uuid.UUID) -> Document | None:
    async with run.deps.session_factory() as sess:
        return await sess.get(Document, doc_id)


async def _run_work(run: Run, work: list[uuid.UUID]) -> None:
    """Process `work` in order. With ``kb_ingest_workers`` > 1 the downloads (one at a time, at
    the client's polite rate, in the same order) overlap with parsing/OCR/embedding of documents
    already fetched. The request rate to the CRTC does not change: only local work runs alongside.
    A bounded queue caps how many fetched documents wait in memory."""
    progress = run.progress
    workers = max(1, _s().kb_ingest_workers)
    # One LangSmith span per document, posted once its outcome is stored (app/ingest/trace.py).
    tracer = await DocTracer.start(run.deps.session_factory, run.case_id) if work else None

    async def traced(doc: Document, started: datetime) -> None:
        if tracer is not None:
            await tracer.emit(doc, started)

    if workers == 1:  # the original sequential loop
        for doc_id in work:
            doc = await _load_doc(run, doc_id)
            if doc is None:
                continue
            started = datetime.now(UTC)
            await _process(run, doc)
            await traced(doc, started)
            progress.done += 1
        return

    queue: asyncio.Queue[tuple[Document, Job, datetime] | None] = asyncio.Queue(
        maxsize=max(1, _s().kb_ingest_queue_size)
    )

    async def fetcher() -> None:
        for doc_id in work:
            doc = await _load_doc(run, doc_id)
            if doc is None:
                continue
            started = datetime.now(UTC)
            job = await _prepare(run, doc)
            if job is None:  # blocked, failed or nothing to do: already recorded
                await traced(doc, started)
                progress.done += 1
                continue
            await queue.put((doc, job, started))
        for _ in range(workers):
            await queue.put(None)

    async def worker() -> None:
        while (item := await queue.get()) is not None:
            doc, job, started = item
            progress.current = doc.title

            async def run_job(_r: Run, _d: Document, job: Job = job) -> None:
                await job()

            await _guarded(run, doc, run_job)
            await traced(doc, started)
            progress.done += 1

    async with asyncio.TaskGroup() as tg:  # an unexpected error cancels the rest and re-raises
        tg.create_task(fetcher())
        for _ in range(workers):
            tg.create_task(worker())


# --------------------------------------------------------------------------- planning


def _needs_work(
    row: Document, rd: records.RecordDoc | None, now: datetime, reprocess: bool = False
) -> bool:
    s = _s()
    sig_changed = bool(rd and rd.signature and rd.signature != row.source_signature)
    st = row.status
    if st == DocumentStatus.pending or sig_changed:
        return True
    if reprocess and st in (DocumentStatus.failed, DocumentStatus.skipped):
        # A reprocess run re-evaluates everything we could read before: fixes to the parser or the
        # type rules must reach documents that were already marked failed/skipped.
        return error_code(row.error) not in STATIC_SKIPS
    if reprocess and embedded_stale(row):
        return True  # made under older rules, or pages still unread: re-parse from the store
    if st == DocumentStatus.failed:
        return is_retryable(row.error)
    if st == DocumentStatus.blocked:
        if error_code(row.error) == "robots_disallowed":
            return True  # costs nothing: robots.txt is cached; allowed if the rules changed
        due = row.attempted_at is None or now - row.attempted_at >= timedelta(
            seconds=s.kb_blocked_retry_s
        )
        return due
    if st == DocumentStatus.embedded and row.kind == "archive" and not (rd and rd.signature):
        # No size/date/etag to compare (HEAD failed): re-check at most once per retry window.
        return row.attempted_at is None or now - row.attempted_at >= timedelta(
            seconds=s.kb_blocked_retry_s
        )
    return False


def _fast_path_blocker(
    rows: list[Document], now: datetime, permitted: Callable[[str], bool] | None = None
) -> bool:
    """True if some document needs network work, so 'up to date' must not be claimed.

    `permitted(url)` says whether a robots.txt exception (the site owner's written permission,
    ``KB_ROBOTS_EXCEPTIONS``) now covers a URL: a document blocked by robots.txt then needs a
    download, even though the record itself has not changed."""
    s = _s()
    for r in rows:
        if (
            permitted
            and r.status == DocumentStatus.blocked
            and error_code(r.error) == "robots_disallowed"
            and permitted(r.source_url)
        ):
            return True
        if r.status == DocumentStatus.pending:
            return True
        if r.status == DocumentStatus.failed and is_retryable(r.error):
            return True
        if (
            r.status == DocumentStatus.blocked
            and error_code(r.error) != "robots_disallowed"
            and (r.attempted_at is None or now - r.attempted_at >= timedelta(seconds=s.kb_blocked_retry_s))
        ):
            return True
    return False


def permitted_by_exceptions() -> Callable[[str], bool] | None:
    """URL -> covered by a configured robots.txt exception (None when none are configured)."""
    if not configured_robots_exceptions():
        return None
    return lambda url: robots_exception_for(url) is not None


def case_is_fresh(
    case: Case, rows: list[Document], now: datetime, permitted: Callable[[str], bool] | None = None
) -> bool:
    """True when nothing needs the network: the case was synced moments ago, under the current
    ingest rules, and no document is waiting for a (re)try. The one predicate behind both the
    sync's no-request shortcut and ``POST /cases/{id}/ensure-fresh``, so they cannot drift."""
    return bool(
        not rules_stale(case)
        and case.last_synced_at
        # An empty record is a valid, settled state: stale_rules above already demands that a
        # listing succeeded (that is what stores the fingerprint), so no rows is not "never synced".
        and (now - case.last_synced_at).total_seconds() < _s().kb_recheck_min_interval_s
        and not _fast_path_blocker(rows, now, permitted)
    )


async def _plan(run: Run, listing: records.RecordListing) -> list[uuid.UUID]:
    """Make the documents table match the listing; return ids that need work (archives first)."""
    docs = listing.documents
    run.listing = {d.url: d for d in docs}
    urls = set(run.listing)
    async with run.deps.session_factory() as s, s.begin():
        existing = {
            d.source_url: d
            for d in await s.scalars(select(Document).where(Document.case_id == run.case_id))
        }
        # Gone from the record (or from its archive): remove, chunks cascade.
        gone = []
        for url, d in existing.items():
            if d.kind == "local_file":
                continue  # added by hand (ingest-file); not part of any listing
            if d.kind == "filing" and (not listing.listing_ok or listing.suspect_empty_filings):
                continue  # the filings endpoint failed or gave a suspect empty answer: proves nothing
            base = url.split("#", 1)[0] if d.kind == "archive_member" else url
            if base not in urls:
                gone.append(d.id)
        if gone:
            await s.execute(delete(Document).where(Document.id.in_(gone)))
            existing = {u: d for u, d in existing.items() if d.id not in set(gone)}

        for rd in docs:
            d = existing.get(rd.url)
            if d is None:
                d = Document(
                    case_id=run.case_id,
                    source_url=rd.url,
                    status=DocumentStatus.pending,
                )
                s.add(d)
                existing[rd.url] = d
            d.title, d.filer, d.filed_date, d.kind = rd.title, rd.filer, _dt(rd.filed_date), rd.kind
            if rd.variant_of and rd.variant_of in urls:
                d.status = DocumentStatus.skipped
                d.error = "duplicate_format: same filing is listed as a PDF"
        await s.flush()

        # Archive members that need a retry make the archive itself due again.
        retry_parents: set[str] = set()
        for d in existing.values():
            if d.kind == "archive_member" and (
                d.status == DocumentStatus.pending
                or (d.status == DocumentStatus.failed and is_retryable(d.error))
                or (
                    run.reprocess
                    and d.status in (DocumentStatus.failed, DocumentStatus.skipped)
                    and error_code(d.error) not in STATIC_SKIPS
                )
                or (run.reprocess and embedded_stale(d))
            ):
                retry_parents.add(d.source_url.split("#", 1)[0])

        work: list[Document] = []
        for rd in docs:
            d = existing[rd.url]
            if d.status == DocumentStatus.skipped and error_code(d.error) == "duplicate_format":
                continue
            if _needs_work(d, rd, run.now, run.reprocess) or rd.url in retry_parents:
                work.append(d)
        if run.reprocess:
            # Hand-added files are not on any listing; reprocess them from the originals store.
            for d in existing.values():
                if (
                    d.kind == "local_file"
                    and d.sha256
                    and run.deps.store.has(d.sha256)
                    and (
                        embedded_stale(d)
                        or (
                            d.status in (DocumentStatus.failed, DocumentStatus.skipped)
                            and error_code(d.error) not in STATIC_SKIPS
                        )
                    )
                ):
                    work.append(d)
        work.sort(key=lambda d: (d.kind != "archive", d.filed_date or datetime.min.replace(tzinfo=UTC)))
        return [d.id for d in work]


def _dt(d) -> datetime | None:
    return datetime(d.year, d.month, d.day, tzinfo=UTC) if d else None


# --------------------------------------------------------------------------- public API


async def _summary(deps: Deps, case_id: uuid.UUID, status: str, newly_embedded: int = 0, **extra) -> dict:
    async with deps.session_factory() as s:
        cov = await coverage(s, case_id)
    return {
        "status": status,
        "total_docs_on_record": cov["total_docs_on_record"],
        "embedded": cov["embedded"],
        "newly_embedded": newly_embedded,
        "skipped": cov["skipped"],
        "blocked": cov["blocked"],
        "failed": [{"title": f["title"], "reason": f["reason"]} for f in cov["failed"]],
        "pending": cov["pending"],
        "incomplete": [{"title": d["title"], "note": d["note"]} for d in cov["incomplete"]],
        "incomplete_count": cov["incomplete_count"],
        "complete": cov["complete"],
        "counts": cov["counts"],
        "reasons": cov["reasons"],
        "truncated": cov["truncated"],
        "last_synced_at": cov["last_synced_at"],
        **extra,
    }


@traceable(
    name="sync_case_knowledge_base",
    run_type="tool",
    process_inputs=lambda i: {k: str(v) for k, v in i.items() if k != "deps"},
)
async def sync_case_knowledge_base(
    case_id: uuid.UUID,
    *,
    deps: Deps | None = None,
    wait_s: float = 0.0,
    force: bool = False,
    reprocess: bool = False,
) -> dict:
    """Bring `case_id`'s knowledge base in line with its public record.

    Plain async function for now; Phase 4 wraps it as a LangChain tool (the case id will come
    from runtime context, never from the model). Returns the coverage summary described in
    PLAN.md section 5 plus ``complete``, ``counts`` and ``reasons``.
    """
    deps = deps or default_deps()
    async with deps.session_factory() as s:
        if await s.get(Case, case_id) is None:
            raise CaseNotFound(str(case_id))

    lock = CaseLock(deps.engine, case_id)
    if not await lock.acquire(wait_s):
        return await _summary(deps, case_id, "in_progress")
    progress = progress_registry.get(case_id)
    if progress.phase not in ("listing", "ingesting"):
        progress.start()
    try:
        result = await _sync_locked(deps, case_id, progress, force, reprocess)
        progress.phase, progress.finished_at, progress.result = "done", datetime.now(UTC), result
        return result
    except BaseException as e:
        progress.phase, progress.finished_at = "error", datetime.now(UTC)
        progress.error = type(e).__name__
        raise
    finally:
        await lock.release()


async def _sync_locked(
    deps: Deps, case_id: uuid.UUID, progress: Progress, force: bool, reprocess: bool = False
) -> dict:
    now = deps.clock()
    started = time.monotonic()
    run = Run(deps=deps, case_id=case_id, now=now, progress=progress)
    try:
        await _reconcile_locked(run)  # files a user added that belong on a missing document
    except Exception:
        log.exception("reconciling uploaded files failed")
    async with deps.session_factory() as sess:
        case = await sess.get(Case, case_id)
        rows = list(await sess.scalars(select(Document).where(Document.case_id == case_id)))
    assert case is not None
    # The ingest rules changed since this case was last synced (or the caller asked): documents
    # that failed or were skipped under the old rules get another look, once.
    suffix = revision_suffix()
    stale_rules = not (case.record_fingerprint or "").endswith(suffix)
    run.reprocess = reprocess or (stale_rules and bool(rows))

    # 1. Synced moments ago and nothing to retry: not even a listing request.
    permitted = permitted_by_exceptions()
    if not force and not run.reprocess and case_is_fresh(case, rows, now, permitted):
        return await _summary(deps, case_id, "up_to_date")

    # 2. List the public record.
    progress.phase = "listing"
    try:
        listing = await record_cache.cached_listing(case, deps.client, force=force)
    except records.RecordListingError as e:
        log.warning("record listing failed: %s", type(e).__name__)
        return await _summary(
            deps, case_id, "listing_failed", error="The public record could not be listed"
        )
    warnings = list(listing.source_errors)
    if listing.dropped_invalid:
        warnings.append(f"{listing.dropped_invalid} listing records were invalid and ignored")

    # 3. Unchanged record and nothing to retry: up to date.
    fp = listing.fingerprint
    if (
        not run.reprocess
        and listing.listing_ok
        and case.record_fingerprint == fp + suffix
        and rows
        and not _fast_path_blocker(rows, now, permitted)
        # Self-heal: a row that vanished from our table (manual delete, partial restore) must be
        # re-created even though the live record itself did not change.
        and {d.url for d in listing.documents} <= {r.source_url for r in rows}
    ):
        async with deps.session_factory() as sess, sess.begin():
            await sess.execute(update(Case).where(Case.id == case_id).values(last_synced_at=now))
        return await _summary(deps, case_id, "up_to_date", warnings=warnings)

    # 4. Make the table match the record, then ingest what needs it.
    work = await _plan(run, listing)
    progress.phase, progress.total, progress.done = "ingesting", len(work), 0
    await _run_work(run, work)
    progress.current = None

    values: dict = {"last_synced_at": now}
    if listing.listing_ok:
        values["record_fingerprint"] = fp + suffix
    async with deps.session_factory() as sess, sess.begin():
        await sess.execute(update(Case).where(Case.id == case_id).values(**values))
    status = "synced" if (run.newly_embedded or work) else "up_to_date"
    return await _summary(
        deps,
        case_id,
        status,
        newly_embedded=run.newly_embedded,
        reused_copies=run.reused_copies,
        warnings=warnings,
        listing_complete=listing.listing_ok,
        elapsed_s=round(time.monotonic() - started, 2),
    )


# --------------------------------------------------------------------------- manual ingest


async def ingest_local_file(
    case_id: uuid.UUID,
    path: Path,
    *,
    title: str | None = None,
    filer: str | None = None,
    for_url: str | None = None,
    deps: Deps | None = None,
) -> dict:
    """Ingest a file the user downloaded by hand (e.g. one the site blocked us from), through
    the same type-check -> parse -> chunk -> embed -> commit path as a download.

    With ``for_url`` it fills the existing (typically ``blocked``) document with that URL;
    otherwise a new document with a ``local-file:`` URL is created."""
    deps = deps or default_deps()
    max_bytes = deps.client.max_document_bytes
    size = path.stat().st_size
    if size > max_bytes:
        raise ValueError(f"file is larger than the {max_bytes} byte limit")
    data = path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()

    lock = CaseLock(deps.engine, case_id)
    if not await lock.acquire(0):
        raise RuntimeError("a sync of this case is in progress; try again shortly")
    try:
        run = Run(deps=deps, case_id=case_id, now=deps.clock(), progress=Progress())
        async with deps.session_factory() as s, s.begin():
            if await s.get(Case, case_id) is None:
                raise CaseNotFound(str(case_id))
            doc = None
            if for_url:
                doc = await s.scalar(
                    select(Document).where(Document.case_id == case_id, Document.source_url == for_url)
                )
                if doc is None:
                    raise ValueError("no document with that URL on this case")
            if doc is None:
                doc = Document(
                    case_id=case_id,
                    source_url=f"local-file://{sha}",
                    title=(title or path.stem)[:300],
                    filer=filer,
                    kind="local_file",
                    status=DocumentStatus.pending,
                )
                existing = await s.scalar(
                    select(Document).where(
                        Document.case_id == case_id, Document.source_url == doc.source_url
                    )
                )
                doc = existing or doc
                s.add(doc)
            elif title:
                doc.title = title[:300]
            if filer and doc.filer is None:
                doc.filer = filer[:300]
        await _guarded(run, doc, _ingest_bytes, data, claimed=filetype.claimed_type("", None, path.name))
        async with deps.session_factory() as s:
            final = await s.get(Document, doc.id)
        return {
            "status": final.status.value if final else "unknown",
            "reason": final.error if final else None,
            "document_id": str(doc.id),
            "title": final.title if final else None,
            "newly_embedded": run.newly_embedded,
        }
    finally:
        await lock.release()


# --------------------------------------------------------------------------- portal upload

_DMID_RE = re.compile(r"DMID=(\d+)", re.IGNORECASE)


def _name_key(name: str) -> str:
    """Comparable form of a file name or title: stem, lower-cased, letters and digits only."""
    return "".join(ch for ch in _display_title(name).lower() if ch.isalnum())


# Where a saved web page came from. Browsers write this into the file itself, so it survives the
# file being renamed after the page title ("Telecom - Staff Letter addressed to ... _ CRTC.html").
_SAVED_FROM_RE = re.compile(rb"<!--\s*saved from url=\(\d+\)\s*([^\s>]+?)\s*-->", re.IGNORECASE)
_MHTML_LOCATION_RE = re.compile(rb"^Snapshot-Content-Location:\s*(\S+)", re.IGNORECASE | re.MULTILINE)
_TAG_RE = re.compile(rb"<(?:link|meta)\b[^>]*>", re.IGNORECASE)
_CANONICAL_RE = re.compile(rb"""\brel\s*=\s*["']?canonical\b""", re.IGNORECASE)
_OG_URL_RE = re.compile(rb"""\bproperty\s*=\s*["']?og:url\b""", re.IGNORECASE)
_URL_ATTR_RE = re.compile(rb"""\b(?:href|content)\s*=\s*["']([^"']+)["']""", re.IGNORECASE)
_HINT_PROBE = 64 * 1024  # these markers sit at the very top of a saved page


def _source_url_hints(content: bytes) -> list[str]:
    """URLs a saved web page says it was saved from, most reliable first. Empty for anything else."""
    head = content[:_HINT_PROBE]
    if filetype.detect_type(content).type not in (filetype.HTML, filetype.TEXT):
        return []
    found: list[bytes] = []
    found += _SAVED_FROM_RE.findall(head)
    found += _MHTML_LOCATION_RE.findall(head)
    for tag in _TAG_RE.findall(head):
        if _CANONICAL_RE.search(tag) or _OG_URL_RE.search(tag):
            m = _URL_ATTR_RE.search(tag)
            if m:
                found.append(m.group(1))
    out: list[str] = []
    for raw in found:
        u = raw.decode("utf-8", "replace").strip()
        if u.lower().startswith(("http://", "https://")) and u not in out:
            out.append(u)
    return out


def _norm_url(url: str) -> str:
    """Comparable form of a URL: no scheme, no "www.", no fragment, no WET "wbdisable" switch."""
    p = urlsplit(url.strip())
    host = (p.hostname or "").lower().removeprefix("www.")
    path = unquote(p.path).rstrip("/").lower()
    query = "&".join(
        q for q in p.query.split("&") if q and not q.lower().startswith("wbdisable")
    ).lower()
    return f"{host}{path}" + (f"?{query}" if query else "")


def _url_stem(url: str) -> str:
    """Distinctive file stem of a document URL ("lt261126" from .../lt261126.htm), or ""."""
    last = unquote(urlsplit(url).path).rstrip("/").rsplit("/", 1)[-1]
    stem = _name_key(last)
    # "index", "default", "notice": too generic to identify one document.
    return stem if len(stem) >= 6 and any(c.isdigit() for c in stem) else ""


def _match_blocked(
    name: str,
    candidates: dict[uuid.UUID, Document],
    content: bytes | None = None,
    *,
    by_name: bool = True,
) -> Document | None:
    """The still-unreadable document on this case that an uploaded file is, or None when unsure.

    In order: its DMID appears in the file name; the saved page names the document's URL inside
    the file ("saved from url", canonical link); the URL's distinctive file stem is in the file
    name; exactly one such document has the same file name (skipped when ``by_name`` is False:
    "only one left with that name" is not evidence once the others have been filled)."""
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    key = _name_key(base)
    ids = set(re.findall(r"\d{5,}", base))
    for doc in candidates.values():
        m = _DMID_RE.search(doc.source_url)
        if m and m.group(1) in ids:
            return doc
    if content is not None:
        by_url: dict[str, list[Document]] = {}
        for doc in candidates.values():
            by_url.setdefault(_norm_url(doc.source_url), []).append(doc)
        for hint in _source_url_hints(content):
            hit = by_url.get(_norm_url(hint), [])
            if len(hit) == 1:
                return hit[0]
    if key:
        by_stem = [d for d in candidates.values() if (st := _url_stem(d.source_url)) and st in key]
        if len(by_stem) == 1:
            return by_stem[0]
    if key and by_name:
        # Titles are often "<kind>: <file name>"; either the whole title or its tail may match.
        same_name = [
            doc
            for doc in candidates.values()
            if key in (_name_key(doc.title or ""), _name_key((doc.title or "").rsplit(": ", 1)[-1]))
        ]
        # Many filers name their file "Intervention.pdf": a name shared by several documents says
        # nothing about WHICH one this is. Guessing would credit the text to the wrong filer (and
        # cite it that way), so the file is added as its own document instead.
        if len(same_name) == 1:
            return same_name[0]
    return None


async def ingest_upload(
    case_id: uuid.UUID,
    filename: str,
    data: bytes,
    *,
    deps: Deps | None = None,
    progress: Progress | None = None,
    target_document_id: uuid.UUID | None = None,
) -> dict:
    """Ingest what a user downloaded from the CRTC site and uploaded through the portal: a ZIP of
    the proceeding's documents, or a single file. Every file goes through the same
    type-check -> parse -> chunk -> embed -> commit path as a download.

    A file that matches a document we could not fetch (blocked/failed/pending) fills that row,
    so its citation keeps pointing at the original CRTC URL. ``target_document_id`` says which
    row a single file is (the user picked it), so nothing is guessed. A file whose bytes are
    already searchable on this case is reported, not added twice. Any other file is added to the
    case as its own ``local_file`` document, so nothing is silently dropped."""
    deps = deps or default_deps()
    s = _s()
    if len(data) > s.kb_max_upload_bytes:
        raise ValueError("the upload is too large")
    detected = filetype.detect_type(data)
    progress = progress or Progress()

    zf: SafeZip | None = None
    entries: list = []
    limits = _archive_limits()
    budget = ReadBudget()  # shared by every nested level of this upload
    if detected.type == filetype.ZIP:
        try:
            zf = await asyncio.to_thread(SafeZip, data, limits, budget)
        except UnsafeArchive as e:
            raise ValueError(f"unsafe_archive: {e.reason}") from e
        entries = list(zf.entries)
    elif len(data) > deps.client.max_document_bytes:
        raise ValueError("the file is larger than the per-document limit")

    lock = CaseLock(deps.engine, case_id)
    if not await lock.acquire(0):
        if zf:
            zf.close()
        raise RuntimeError("a sync of this case is in progress; try again shortly")
    results: list[dict] = []
    try:
        run = Run(deps=deps, case_id=case_id, now=deps.clock(), progress=progress)
        async with deps.session_factory() as sess:
            if await sess.get(Case, case_id) is None:
                raise CaseNotFound(str(case_id))
            rows = await sess.scalars(
                select(Document).where(
                    Document.case_id == case_id,
                    Document.status.in_(
                        (DocumentStatus.blocked, DocumentStatus.failed, DocumentStatus.pending)
                    ),
                    Document.kind != "archive",
                )
            )
            candidates = {d.id: d for d in rows}
            searchable_shas = set(
                await sess.scalars(
                    select(Document.sha256).where(
                        Document.case_id == case_id,
                        Document.status == DocumentStatus.embedded,
                        Document.sha256.is_not(None),
                    )
                )
            )
        target: Document | None = None
        if target_document_id is not None:
            target = candidates.get(target_document_id)
            if target is None:
                raise ValueError("that document is not one that is missing from this case")
            if zf:
                raise ValueError("add a single file for one document, not a ZIP")

        progress.phase = "ingesting"
        progress.total = len(entries) if zf else 1
        progress.done = 0

        async def add_file(name: str, content: bytes) -> None:
            sha = hashlib.sha256(content).hexdigest()
            doc = target or _match_blocked(name, candidates, content)
            matched = doc is not None
            if doc is None and sha in searchable_shas:
                results.append(
                    {"name": name, "status": "already_searchable", "reason": None, "matched": False}
                )
                return
            if doc is not None:
                candidates.pop(doc.id, None)
            else:
                url = f"local-file://{sha}"
                async with deps.session_factory() as sess, sess.begin():
                    existing = await sess.scalar(
                        select(Document).where(Document.case_id == case_id, Document.source_url == url)
                    )
                    doc = existing or Document(
                        case_id=case_id,
                        source_url=url,
                        title=_display_title(name),
                        kind="local_file",
                        status=DocumentStatus.pending,
                    )
                    sess.add(doc)
            await _guarded(
                run, doc, _ingest_bytes, content, claimed=filetype.claimed_type("", None, name)
            )
            async with deps.session_factory() as sess:
                final = await sess.get(Document, doc.id)
            if final and final.status == DocumentStatus.embedded:
                searchable_shas.add(sha)
            results.append(
                {
                    "name": name,
                    "status": final.status.value if final else "unknown",
                    "reason": final.error if final else None,
                    "matched": matched,
                    "title": final.title if final else None,
                }
            )

        def refuse(name: str, status: DocumentStatus, reason: str) -> None:
            results.append(
                {"name": name, "status": status.value, "reason": reason, "matched": False}
            )

        async def walk(archive: SafeZip, depth: int, prefix: str) -> None:
            """One level of the upload. A member that fails or is refused is reported alone; a
            member that is itself a ZIP is opened (same depth rule as a synced archive)."""
            for entry in archive.entries:
                name = f"{prefix}{entry.name}"
                progress.current = _display_title(name)
                if entry.skip_reason:
                    refuse(name, *skip_outcome(entry.skip_reason))
                    progress.done += 1
                    continue
                try:
                    content = await asyncio.to_thread(archive.read, entry)
                except MemberError as e:
                    refuse(name, DocumentStatus.failed, parse_reason(e.code))
                    progress.done += 1
                    continue
                if filetype.detect_type(content).type != filetype.ZIP:
                    await add_file(name, content)
                    progress.done += 1
                    continue
                if depth >= s.kb_max_zip_depth:
                    refuse(name, DocumentStatus.failed, parse_reason("nesting_too_deep"))
                    progress.done += 1
                    continue
                try:
                    inner = await asyncio.to_thread(SafeZip, content, limits, budget)
                except UnsafeArchive as e:
                    refuse(name, DocumentStatus.failed, f"unsafe_archive: {e.reason}")
                    progress.done += 1
                    continue
                try:
                    progress.total += len(inner.entries)
                    await walk(inner, depth + 1, f"{name}/")
                finally:
                    inner.close()
                progress.done += 1  # the inner ZIP itself

        try:
            if zf:
                await walk(zf, 1, "")
            else:
                progress.current = _display_title(filename)
                await add_file(filename, data)
                progress.done += 1
        finally:
            if zf:
                zf.close()
        progress.current = None
        embedded = [r for r in results if r["status"] == "embedded"]
        already = [r["name"] for r in results if r["status"] == "already_searchable"]
        try:
            # Files added earlier that the matcher can now place (or that duplicate a document).
            relinked = await _reconcile_locked(run)
        except Exception:
            log.exception("reconciling uploaded files failed")
            relinked = 0
        return {
            "status": "uploaded",
            "files": len(results),
            "embedded": len(embedded),
            "matched": sum(1 for r in embedded if r["matched"]),
            "added": sum(1 for r in embedded if not r["matched"]),
            "already": already,
            "relinked": relinked,
            "rejected": [r for r in results if r["status"] not in ("embedded", "already_searchable")],
            "newly_embedded": run.newly_embedded,
        }
    finally:
        await lock.release()


# --------------------------------------------------------------------------- reconcile uploads

_MOVED_FIELDS = (
    "sha256", "mime", "detected_type", "bytes", "n_paragraphs", "n_segments", "numbering", "note",
    "ocr_pages", "pages_needing_ocr", "ocr_confidence", "ingest_revision", "fetched_at",
)


async def _reconcile_locked(run: Run) -> int:
    """Clean up files a user added that did not land on the document they are (call under the case
    lock). A searchable ``local_file`` that the matcher now ties to a missing (blocked / failed /
    pending) document moves onto that document: its chunks are re-pointed, not re-embedded, so the
    record and the citations keep the CRTC URL. A ``local_file`` whose bytes duplicate another
    searchable document is removed. Returns how many rows were moved or removed."""
    deps, case_id = run.deps, run.case_id
    async with deps.session_factory() as s:
        rows = list(await s.scalars(select(Document).where(Document.case_id == case_id)))
    locals_ = [d for d in rows if d.kind == "local_file" and d.status == DocumentStatus.embedded and d.sha256]
    if not locals_:
        return 0
    candidates = {
        d.id: d
        for d in rows
        if d.kind not in ("archive", "local_file")
        and d.status in (DocumentStatus.blocked, DocumentStatus.failed, DocumentStatus.pending)
    }
    other_shas = {
        d.sha256 for d in rows if d.kind != "local_file" and d.status == DocumentStatus.embedded and d.sha256
    }
    changed = 0
    for lf in locals_:
        if lf.sha256 in other_shas:
            async with deps.session_factory() as s, s.begin():
                await s.execute(delete(Document).where(Document.id == lf.id))  # chunks cascade
            changed += 1
            continue
        if not candidates or not deps.store.has(lf.sha256):
            continue
        data = await asyncio.to_thread(deps.store.read, lf.sha256)
        doc = _match_blocked(lf.title or "", candidates, data, by_name=False)
        if doc is None:
            continue
        candidates.pop(doc.id, None)
        async with deps.session_factory() as s, s.begin():
            await s.execute(update(Chunk).where(Chunk.document_id == lf.id).values(document_id=doc.id))
            await s.execute(
                update(Document)
                .where(Document.id == doc.id)
                .values(
                    status=DocumentStatus.embedded,
                    error=None,
                    attempted_at=run.now,
                    **{f: getattr(lf, f) for f in _MOVED_FIELDS},
                )
            )
            await s.execute(delete(Document).where(Document.id == lf.id))
        other_shas.add(lf.sha256)
        changed += 1
    return changed


async def reconcile_uploads(case_id: uuid.UUID, *, deps: Deps | None = None, wait_s: float = 30.0) -> int:
    """`_reconcile_locked` for one case, taking the case lock (CLI and one-off repairs)."""
    deps = deps or default_deps()
    lock = CaseLock(deps.engine, case_id)
    if not await lock.acquire(wait_s):
        raise RuntimeError("a sync of this case is in progress; try again shortly")
    try:
        run = Run(deps=deps, case_id=case_id, now=deps.clock(), progress=Progress())
        return await _reconcile_locked(run)
    finally:
        await lock.release()
