# Build plan: CRTC ingestion completeness

Date: 2026-11-27. Author: tech-lead. Inputs: `docs/decisions/001-crtc-ingestion-completeness.md`
(decided, do not reopen), `docs/engineering/ingestion-audit.md` (gaps F6, F8, F9, F10), the
founder's spec Parts C–F (summarised in the brief), and the current working tree (uncommitted
founder changes are the truth). Paths are relative to `backend/` unless they start with `frontend/`
or `docs/`.

Rules for every engineer:
- Write source files with the Write/Edit tools, not the shell (the shell expands `\x` escapes).
- `cd backend && uv run pytest` and `uv run ruff check .` must pass at the end of each milestone.
  A test that needs Tesseract or LibreOffice must `pytest.skip` with the reason
  `"Tesseract not installed (set KB_TESSERACT_PATH)"` / `"LibreOffice not installed (set KB_SOFFICE_PATH)"`
  when the binary is absent. Never fake a pass.
- Document text is never logged (unchanged rule). The CRTC client's robots/HTTPS/SSRF rules are
  never weakened.
- Tesseract and LibreOffice are **not installed on the dev machine yet** (checked 2026-11-27).
  Expect the "tool absent" paths to be the ones that run locally until they are.

---

## 1. Design

### 1.1 Data model: migration `alembic/versions/0005_ingest_completeness.py` (M1 owns it, alone)

One migration adds every column the later milestones need, so M2–M5 never write a migration and
never collide. All new columns are nullable (old rows stay valid; they are refilled by the
re-chunk described in 1.7).

**documents**
| column | type | meaning |
|---|---|---|
| `parent_id` | UUID FK `documents.id` ON DELETE CASCADE, indexed | the archive (or nested archive member) this row came from |
| `member_path` | Text | display path inside the outer archive, e.g. `Bundle.zip/inner.zip/a.pdf` |
| `archive_depth` | SmallInteger | 1 = member of a top-level ZIP; nested members 2, 3 |
| `expected_members` | Integer | set on every container row: central-directory file entries, **including** OS junk. NOT NULL means "this row is a container" |
| `n_segments` | Integer | segments the parser produced |
| `ocr_pages` | Integer | pages whose text came from OCR |
| `pages_needing_ocr` | Integer | pages with no usable text that were NOT OCR'd (tool absent, cap, time budget) |
| `ocr_confidence` | Float | mean Tesseract confidence (0–100) over OCR'd words; NULL if no OCR |
| `ingest_revision` | SmallInteger | `INGEST_REVISION` that produced the current chunks |

**chunks**: `page_end` Integer, `para_label_start` Text, `para_label_end` Text, `ordinal_start`
Integer, `ordinal_end` Integer, `page_pos_start` Integer, `page_pos_end` Integer, `sheet` Text,
`row_start` Integer, `row_end` Integer, `source` Text with
`CHECK (source IS NULL OR source IN ('text','ocr','mixed'))`, `ocr_confidence` Float.
Existing `para_start`/`para_end`/`page` keep their meaning (see 1.5), so retrieval and
`get_paragraphs` keep working.

**Identity (decision 2).** Drop the unique constraint on `documents.source_url` and add
`UniqueConstraint("case_id", "source_url", name="uq_documents_case_source_url")`. 0001 declared it
inline (`unique=True`), so Postgres named it `documents_source_url_key`; the migration must look the
name up in `pg_constraint` rather than hard-code it. Downgrade: restore the global unique only if no
`source_url` appears twice; otherwise raise with a clear message (do not delete data).
`models.py` mirrors all of this (`source_url` loses `unique=True`; `__table_args__` gains the
composite constraint and the `parent_id` index).

**Code that assumed global uniqueness** (M1 fixes): `pipeline.ingest_local_file` (lines ~906–911,
"already attached to a different case") and `pipeline.ingest_upload` (~1043–1054) look up by
`(case_id, source_url)` and simply create the row in this case. Grep for `source_url ==` again
after the change; `_plan` and `_process_archive` already filter by case.

### 1.2 Parser contract: worker segments (M1 defines, M3 fills, M4 consumes)

`app/ingest/chunk.py::Block` stays the transport type, with new optional fields (all defaulted,
so `tests/fakes.py::fast_parse` and existing callers keep working):

```
text: str; page: int|None = None; page_end: int|None = None
y0: float|None = None; y1: float|None = None    # PDF only: block top/bottom as a fraction of page height
sheet: str|None = None; row: int|None = None     # spreadsheets: sheet name, 1-based sheet row
slide: bool = False                              # True when page is a PPTX slide number
source: str = "text"                             # "text" | "ocr"
ocr_confidence: float|None = None                # mean word confidence for this block (OCR only)
```

`ParsedDocument` gains `ocr_pages: int = 0`, `pages_needing_ocr: int = 0`,
`ocr_confidence: float|None = None`, `notes: list[str] = []` (e.g. `rows_capped: 50000 of 61234 rows`).
`parse.py::_WorkerBlock`/`_WorkerResult` validate each new field with bounds (`y0`,`y1` in [0,1],
`sheet` ≤ 200 chars, `row` ≤ 10^7, `source` in {text, ocr}, confidence in [0,100]); anything else is
`malformed` (the worker is untrusted).

### 1.3 Module boundaries

| module | zone | owns |
|---|---|---|
| `parse_worker.py` | untrusted bytes, sandboxed | bytes -> raw Blocks. Per-format extraction, per-page OCR (spawns Tesseract), DOCX numbering recovery, table rows, XLSX rows. No cleaning heuristics. |
| `parse.py` | parent | sandbox runner (existing) + new `convert_legacy()` (LibreOffice, own sandbox) + result validation + timeout selection by kind. |
| `tools.py` (new) | parent | detect Tesseract/LibreOffice: path, version, languages; cached per process. |
| `filetype.py` | parent | magic-byte typing; new `IMAGE` type; OLE/ODF subtype (`ole_kind()`, `odf_kind()`). |
| `archive.py` | parent | ZIP listing: name decoding, junk classification, duplicate ordinals, per-member read results (no exception aborts the loop). |
| `segments.py` (new, pure) | parent | Blocks -> Segments: header/footer strip, page-number strip, cross-page merge, author-label detection + sequence validation, `ordinal`, `page_pos`. |
| `chunk.py` | parent, pure | Segments -> ChunkOut (merge short / split long), chunk text rendering (`N. ` prefix kept). |
| `cite.py` (new, pure) | parent | `render_citation(...) -> str`; used by retrieval and citations. |
| `pipeline.py` | parent | orchestration, statuses/reasons, archive recursion, revision handling. |
| `report.py` (new) | parent | the Part F report (SQL aggregates) + integrity verdict. |

### 1.4 Part C: ZIP

`archive.py`
- **Name decoding.** If `info.flag_bits & 0x800` is unset, `raw = info.filename.encode("cp437")`;
  try `raw.decode("utf-8")` (strict), else `raw.decode("cp1252", errors="replace")`. `Entry` gets
  `name` (decoded) and keeps `_bad_name` checks on both the raw and decoded names.
- **Junk.** `__MACOSX/` prefix, basename starting `._`, `.DS_Store`, `Thumbs.db`, `desktop.ini` ->
  `Entry.skip_reason = "os_junk"`. Junk still gets a row (spec: one row per member).
- **Duplicates.** `Entry.dup_index` = 1 for the first entry with a given decoded name, 2, 3... in
  central-directory order.
- **Encrypted** -> `skip_reason = "password_protected"` (rendered failed, see below).
- **Reading.** `read(entry)` returns bytes or raises `MemberError(code)` with code
  `corrupt_member` (CRC/truncated/unsupported method) or `unsafe_member` (inflates past cap/ratio).
  Neither aborts the archive; only central-directory problems (`bad_zip`, `too_many_entries`,
  `path_traversal`, `symlink`, declared `too_large_uncompressed`, declared `zip_bomb`) stay
  `UnsafeArchive` and fail the whole archive row with `unsafe_archive: <reason>`.
- `SafeZip.expected_members` = number of non-directory entries (junk included).
- `is_nested_archive` is removed; nesting is decided by the pipeline.

**Member URL scheme** (must keep existing rows): `member_url(parent_url, name, dup_index)`
- `h = sha1(decoded_name)[:16]` exactly as today; first occurrence: `{parent_url}#m={h}` (identical
  to today's URLs for unique names, so existing rows match and are not re-created).
- duplicates: `{parent_url}#m={h}~{dup_index}` (`~2`, `~3`).
- nested: the parent of an inner member is the inner ZIP's own member URL, so a depth-2 member is
  `{outer}#m={h1}/m={h2}` (`/` joins levels; `member_url` appends `/m=` when `parent_url` already
  contains `#`). `url.split("#", 1)[0]` still yields the top-level archive URL, so `_plan`'s
  "gone" logic and `check.py` keep working, and the prefix query in `_process_archive`
  (`source_url LIKE outer#m=%`) returns every nested row.
- Names that were non-ASCII and not UTF-8-flagged hash differently after the decoding fix: those
  rows are deleted and re-created once (acceptable; noted in risks).

`pipeline._process_archive` becomes a recursive `_expand(run, container_row, data, depth)`:
- sets `expected_members` on the container row; every entry gets a child row with `parent_id`,
  `member_path`, `archive_depth`, `kind="archive_member"`, even if skipped.
- statuses: `os_junk` -> **skipped** `os_junk: operating-system metadata file` (add to
  `STATIC_SKIPS` and to `status.BENIGN_SKIP_PREFIXES`); `password_protected` -> **failed**
  `password_protected: password-protected`; `corrupt_member` -> **failed**
  `corrupt_member: this file inside the archive is corrupt`; `unsafe_member` -> **failed**
  `unsafe_member: inflates past the size/ratio cap`; `member_too_large` -> failed (was skipped).
- a member whose bytes are a ZIP: if `depth < kb_max_zip_depth` (3) recurse with the same
  `ArchiveLimits` budget shared across levels (one `read_total` counter); the inner row is a
  container (`expected_members` set, status embedded when expanded). At depth 3 a nested ZIP is
  **failed** `nesting_too_deep: archive nested deeper than 3 levels`.
- the archive row is only marked embedded after the loop; reconciliation itself is the report's
  job (1.8), but `_expand` logs a warning if `count(children) != expected_members`.
- when reprocessing and the archive's sha256 is in the store with an unchanged signature, read it
  from the store instead of downloading (same rule `_process_plain` uses).
- `status._counted` excludes any embedded row with `expected_members IS NOT NULL` (not just
  `kind == "archive"`), so nested containers are not counted as documents.
- `ingest_upload` uses the same `SafeZip` changes; nested ZIPs in uploads are expanded with the same
  depth rule (reuse `_expand` with `parent_id` = None and `local-file://` URLs).

**Truncated downloads.** `client._stream_once` today does not compare received bytes with
`Content-Length`. Add: if the response has `content-length`, no `content-encoding` (or `identity`),
and `len(buf) != int(content-length)`, raise `httpx.RemoteProtocolError`-equivalent handled as a
transport failure, so the normal retry loop applies and the final error is
`FetchFailed("truncated: got X of Y bytes")`. The pipeline records `fetch_failed: truncated`
(retryable) and never parses it. Test via `httpx.MockTransport` returning a body shorter than the
declared header (if httpx rewrites the header, use `httpx.ByteStream` with an explicit header).

### 1.5 Part D: segments per format (worker) and cleaning (segments.py)

Status rule for every format (pipeline): after `segments.py`, total text >= 50 chars -> chunk and
embed; otherwise **failed** with the parser's reason (`empty`, `needs_ocr: ...`,
`ocr_empty: OCR found no text on N page(s)`). `MIN_TEXT_CHARS` in the worker becomes 50.

**PDF** (worker): blocks with `page`, `y0`, `y1` (fractions of page height). Per page, if the text
layer has < `kb_ocr_min_page_chars` (25) chars, the page is an OCR candidate:
- rasterise with PyMuPDF at 300 dpi (`page.get_pixmap(dpi=300)`), refuse pixmaps > 60 MP;
- pipe PNG bytes to `tesseract stdin stdout -l <langs> --dpi 300 tsv` (no temp files: the worker
  still never writes to disk), per-page timeout `kb_ocr_page_timeout_s` (60);
- parse TSV, group words by (`block_num`, `par_num`) into blocks with `source="ocr"`,
  `ocr_confidence` = mean of word confs >= 0, `y0/y1` from the word boxes;
- the page's OCR blocks replace its (near-empty) text-layer blocks.
Tesseract is called directly (its TSV is what `pytesseract.image_to_data` returns) so the worker
needs neither pytesseract nor Pillow. If no Tesseract path was passed, or the OCR page cap
(`kb_ocr_max_pages`, 200) or the worker's own time budget (`kb_ocr_parse_timeout_s` minus 30 s) is
hit, the page counts in `pages_needing_ocr` instead. If the whole document then has < 50 chars:
fail `needs_ocr: no text layer; install Tesseract to read scanned pages` (tool absent) or
`ocr_limit: N scanned pages exceed the OCR cap` (cap/budget).

**Partly scanned PDFs** are no longer silently "embedded with pages missing": if
`pages_needing_ocr > 0` the document is embedded (its text pages are searchable) **but**
`pages_needing_ocr` is stored, `note` says which reason, `status.coverage` treats it as incomplete
(`complete = False`, listed under a new `incomplete` list), and the report lists it as "needs OCR".
It is re-processed automatically once Tesseract appears (1.7).

**Images** (new `filetype.IMAGE`: PNG `\x89PNG`, JPEG `\xff\xd8\xff`, TIFF `II*\0`/`MM\0*`;
extensions `.png .jpg .jpeg .tif .tiff`; claim family `image`): worker opens with
`pymupdf.open(path)` (multi-page TIFF -> one page per frame), OCRs each page as above,
`page` = frame number. Without Tesseract: **skipped** `needs_ocr: image; install Tesseract`.

**DOCX** (worker): walk `w:body` children in document order.
- `w:p`: text as today; numbering: read `word/numbering.xml` (abstractNum levels: `w:start`,
  `w:numFmt`, `w:lvlText`) and `word/styles.xml` (style-linked `w:numPr`), resolve
  `numId -> abstractNumId`, keep counters per (abstractNumId, ilvl), reset deeper levels when a
  shallower level increments, honour `w:lvlOverride/w:startOverride`. Render the label from
  `lvlText` (`%1.` -> `12.`, `(%2)` -> `(a)` for `lowerLetter`, roman for `lowerRoman`) and prefix
  it to the paragraph text (`"12. text"`), so `segments.py` validates it like any printed label.
  `numFmt` `bullet`/`none` produce no label. Both parts go through `_open_part` (size/ratio caps).
- `w:tbl`: one Block per `w:tr`, cells' text joined `" | "` (nested tables flattened into their cell).
- DOCX has no pages: `page=None`.

**Legacy via LibreOffice** (`parse.convert_legacy(path, target)`, parent side, its own sandbox):
OLE subtype by scanning for UTF-16LE stream names (`WordDocument` -> docx, `Workbook`/`Book` ->
xlsx, `PowerPoint Document` -> pptx); ODF subtype from the `mimetype` member (`text` -> docx,
`spreadsheet` -> xlsx, `presentation` -> pptx). Unknown OLE (e.g. `.msg`) stays
`unsupported_type: ole`. RTF keeps its native parser (works without LibreOffice).
- Command: `soffice --headless --norestore --nolockcheck --nodefault
  -env:UserInstallation=file:///<tmp>/profile --convert-to <target> --outdir <tmp>/out <tmp>/in.<ext>`
  in one `TemporaryDirectory` per call (fresh profile = no single-instance clash, no state).
- Sandbox: reuse `_WindowsJob` with a new `active_processes` parameter (LibreOffice needs
  `soffice.exe` + `soffice.bin`: use 8) and `kb_convert_memory_mb` (2048); POSIX: `RLIMIT_AS` via
  `preexec_fn`. Timeout `kb_convert_timeout_s` (120), tree killed on expiry. Scrubbed env.
- Output must be exactly one file, <= `crtc_max_document_bytes`, and `filetype.detect_type` must
  say the target type; then it is parsed by the normal worker. The converted bytes are not stored
  (the original's sha256 stays the document's identity).
- Reasons: tool absent -> **skipped** `needs_libreoffice: install LibreOffice to read legacy
  .doc/.xls/.ppt/OpenDocument files`; non-zero exit/no output -> failed `conversion_failed`;
  timeout -> failed `conversion_timeout`.

**XLSX**: header row = first non-empty row of each sheet. Each later row -> Block
`"<Sheet> row N: hdr1: v1 | hdr2: v2"` (empty cells omitted; a cell without a header uses its column
letter), `sheet`, `row` = the `r` attribute. Cap `kb_xlsx_max_rows` (50,000) per workbook: stop and
add note `rows_capped: 50000 of <n> rows indexed`. The old `"Sheet: X"` heading blocks go away.
**PPTX**: as today, `page` = slide number, `slide=True`. **HTML**: one Block per `<p>`, `<li>`,
heading, and per `<tr>` (cells joined `" | "`). **TEXT/RTF**: unchanged.

**segments.py** (pure; input Blocks, output `Segment(text, page, page_end, ordinal, page_pos,
para_num, para_label, sheet, row, source, ocr_confidence)`), in this order:
1. clean text (`chunk.clean_text`), drop empties; `"12."` alone joins the next block (existing rule).
2. Running headers/footers (paged docs with >= 3 pages): a block whose `y1 < 0.12` or `y0 > 0.88`
   is a band candidate; normalise (lowercase, digits -> `#`, whitespace collapsed); any normalised
   text found in a band on > 50% of pages is removed everywhere it appears in a band. Without
   `y0/y1` (OCR fallback) use first/last block of each page instead.
3. Bare page numbers (`_PAGE_NOISE`, plus `- 4 -`, `Page 4`) removed.
4. Cross-page merge: last segment of page p not ending in `. ! ? : ; " ” )` and first segment of
   page p+1 starting lowercase -> one segment, `page_end = p+1`. Never across sheets or slides.
5. Labels: styles `12.`, `(12)`, `12)`, `para 12` / `paragraph 12`, and sub-labels `12(a)` or a
   bare `(a)`/`(i)` inside paragraph 12 -> label `12(a)`. Pick the dominant top-level style (most
   sequence-valid hits); validate the sequence with today's rules (start 0..2, gaps <= 2,
   `MIN_NUMBERED` 3, share >= 0.3). If not valid: no labels at all (`numbering="synthetic"`).
   Labelled: `para_num` = integer part, `para_label` = as written normalised (`"12"`, `"12(a)"`),
   unlabelled blocks attach to the previous paragraph (existing rule); text before the first
   label is paragraph 0.
6. `ordinal` = 1..N in document order; `page_pos` = 1..k within its page (start page).

`chunk.build_paragraphs`/`chunk_paragraphs` become thin adapters over `segments.py` + the new
chunker so `tests/test_chunk.py` keeps working; any existing test whose expectation changes on
purpose (packing size) is updated in the same PR and named in the PR description.

### 1.6 Part E: chunks and citations

Chunker (`chunk.py`): one chunk per segment, except consecutive segments that are each < 200 chars,
on the same page (and same sheet) merge until ~1,500 chars; a segment > 2,000 chars is split at
sentence boundaries (words as last resort), every piece keeping the segment's labels/page. Chunk
fields: `para_start/para_end` = `para_num` range when labelled, else `ordinal` range (exactly what
`para_start/para_end` mean today, so `get_paragraphs` is unchanged); `page`, `page_end`,
`para_label_start/end`, `ordinal_start/end`, `page_pos_start/end`, `sheet`, `row_start/end`,
`source` (`text`/`ocr`/`mixed`), `ocr_confidence` (mean of OCR segments). Labelled chunk text still
starts every paragraph with `N. ` (sub-labels render as `(a) ...` without a new `N. `) and
paragraphs are separated by a blank line.

`cite.py::render_citation(*, page, page_end, label_start, label_end, page_pos_start, page_pos_end,
ordinal_start, ordinal_end, sheet, row_start, row_end, source, slide=False) -> str`:
| case | output |
|---|---|
| author label | `p. 4, ¶12` / `p. 4, ¶12–13` / `pp. 4–5, ¶7` / no page: `¶12` |
| no label, paged | `p. 4, paragraph 3 (position on page)` / `paragraphs 3–4 (position on page)` |
| no label, unpaged (DOCX/HTML/TXT) | `paragraph 17 (position in document)` |
| spreadsheet | `Rates, row 12` / `Rates, rows 12–15` |
| slide | `slide 4, ¶2` / `slide 4, paragraph 2 (position on slide)` |
| any OCR text (`source` ocr/mixed) | append ` (OCR)` |
Rendered at read time (not stored), so a format change needs no re-ingest.

Wiring: `retrieval.Hit` gains `cite: str = ""` plus the new chunk fields with defaults (Hit is
rebuilt from dicts; defaults keep old dicts valid). `_hit` and `get_paragraphs` compute `cite`
(range from the first and last chunk returned). `citations._citation` adds `cite`, `page_end`.
`tools/search.py::_wrap` adds a `cite="..."` attribute. `frontend/lib/api.ts::Citation` gets
`cite?: string`; `CitationPanel.tsx` shows `citation.cite` when present and falls back to today's
`¶ x · page y` for answers saved before this change.

### 1.7 Revisions and tool changes

- `INGEST_REVISION = 3`. `REVISION_SUFFIX` becomes `revision_suffix()` =
  `f"#r{INGEST_REVISION}{'o' if ocr_available else ''}{'l' if libreoffice_available else ''}"`, so
  installing Tesseract or LibreOffice triggers the existing once-per-case reprocess. Every use
  (`case_is_fresh`, `_sync_locked`) calls the function (tool probes are cached).
- Reprocess also covers **embedded** documents with `ingest_revision < INGEST_REVISION` or
  `pages_needing_ocr > 0`: re-parse from the originals store (no download) and replace chunks.
  The `same_bytes and _has_chunks` shortcut in `_ingest_bytes` applies only when
  `doc.ingest_revision == INGEST_REVISION`.
- `needs_ocr`/`needs_libreoffice` stay out of `PERMANENT_FAILURES`-style blocking for reprocess
  (they are not in `STATIC_SKIPS`), so a tool install reaches them.

### 1.8 Part F: report, refresh, scheduling, alerts

`app/ingest/report.py`: `async build_report(session, notice=None) -> dict` with SQL aggregates (no
N+1), and `integrity_problems(report) -> list[str]`. Per case (cases with any document row):
files (counted rows), embedded, needs-OCR (`needs_ocr`, `ocr_*` reasons, plus embedded with
`pages_needing_ocr > 0`), unsupported (`unsupported_type`, `needs_libreoffice`), failed, blocked,
skipped; ZIP reconciliation per container (`count(children by parent_id) == expected_members`
-> OK, else MISMATCH with both numbers); every non-embedded doc with its reason; segment total,
% embedded docs with `numbering='source'`, % chunks with `source` in (ocr, mixed), docs with
`ocr_confidence < 60`. Global: cases whose `document_links` contain an `/listes-lists/interventions/`
URL, `last_synced_at` set, and zero `kind='filing'` rows (audit F1), and tool status (paths,
versions, `eng`/`fra` present). **Integrity problems (exit 1):** any reconciliation MISMATCH, any
`internal_error`, any interventions-link-zero-filings case, any `pending` row whose
`attempted_at` (or case `last_synced_at`) is > 24 h old. Blocked/unsupported/needs-OCR are reported,
not integrity problems.
CLI: `uv run python -m app.cli report [--case NOTICE] [--json]`; human table by default.

`refresh-all`:
- scope `active` = `chatted` ∪ cases with `lower(trim(status)) = 'open'` (same normalisation as
  `crtc/cases.py::_normalize_status`); CLI choices `chatted|active|all`.
- job lock: Postgres advisory lock `(0x52465348 /* "RFSH" */, 0)` on a dedicated connection
  (generalise `CaseLock` to take the two keys). Busy -> print `{"status": "already_running"}`,
  exit 0 (the overlap is expected, not an alert).
- exit code: 0 clean; 1 if `summary["errors"] > 0` or any case returned `listing_failed`. Count
  listing failures in the summary.
- `app/jobs/alert.py::send_alert(payload)`: when the CLI exits non-zero (refresh-all or report) and
  `alert_webhook_url` is set (https only), POST JSON `{"job","scope","exit_code","cases","errors",
  "integrity_problems","at"}` with `httpx` (10 s timeout, one retry). Counts only: no titles, URLs,
  reasons or document text. Never log the webhook URL. Failure to alert is logged, not raised.

Scripts (Windows; PowerShell 5.1 compatible):
- `scripts/run-refresh.ps1 -Scope active|all`: `Set-Location` to `backend`, run
  `uv run python -m app.cli refresh-all --scope $Scope` then `uv run python -m app.cli report`,
  append both outputs to `logs/refresh-YYYY-MM-DD.log`; if either exit code is non-zero, append a
  timestamped line (job, scope, exit codes) to `logs/alerts.log`; exit with the worst code.
  (Python sends the webhook; the script's `alerts.log` line also covers Python crashing.)
- `scripts/register-refresh-tasks.ps1 [-WhatIf]`: registers `CRTC KB refresh (active)` every 6 h
  and `CRTC KB refresh (all)` weekly (Sunday 03:00) with `New-ScheduledTaskSettingsSet
  -MultipleInstances IgnoreNew -ExecutionTimeLimit` (5 h / 23 h), running as the current user,
  "run whether logged on or not" left to the founder. `-WhatIf` prints what it would register.
  **Running it is a separate founder-approved step; no engineer runs it without `-WhatIf`.**
- Add `backend/logs/` to `.gitignore`. Config: `alert_webhook_url: str = ""`.

### 1.9 New settings (`config.py`, all in `.env.example`)

`kb_tesseract_path` (default `C:\Program Files\Tesseract-OCR\tesseract.exe` on Windows, else
`shutil.which("tesseract")`), `kb_ocr_langs="eng+fra"`, `kb_ocr_min_page_chars=25`,
`kb_ocr_page_timeout_s=60`, `kb_ocr_parse_timeout_s=600`, `kb_ocr_max_pages=200`,
`kb_soffice_path` (default `C:\Program Files\LibreOffice\program\soffice.exe` / `which soffice`),
`kb_convert_timeout_s=120`, `kb_convert_memory_mb=2048`, `kb_xlsx_max_rows=50000`,
`kb_max_zip_depth=3`, `alert_webhook_url=""`. `parse.py` passes the OCR settings to the worker as
`KB_*` environment variables (the env is scrubbed, so they must be added explicitly) and passes
`KB_TESSERACT_PATH` only when `tools.ocr_available()`. The Job object's `ActiveProcessLimit` for the
parse worker goes from 4 to 6 (launcher + interpreter + tesseract + slack). Kinds `pdf` and `image`
use `kb_ocr_parse_timeout_s` when OCR is available, else `kb_parse_timeout_s`.

`tools.py`: `ocr_status()` / `libreoffice_status()` return `{available, path, version, langs, reason}`;
probe = run `<path> --version` (and `--list-langs` for Tesseract) with a 15 s timeout, cache for the
process. Missing `fra` -> OCR runs with `eng` only and the report shows a warning.

---

## 2. Milestones

Owner is `backend-engineer` unless stated. "Parallel" means no shared files.

### M1: Foundation (identity, schema, contracts). Blocks M2–M5. ~0.5 day.
Files: `alembic/versions/0005_ingest_completeness.py` (new), `app/models.py`, `app/ingest/chunk.py`
(Block fields only), `app/ingest/parse.py` (`_WorkerBlock`/`_WorkerResult`/`ParsedDocument` fields
only), `app/config.py` (all settings in 1.9), `.env.example`, `app/ingest/pipeline.py`
(`ingest_local_file`, `ingest_upload` lookups only), `tests/test_migration_0005.py` (new),
`tests/test_pipeline.py`, `tests/test_parse.py`.
Acceptance:
- `tests/test_migration_0005.py`: `test_0005_upgrade_downgrade_upgrade`; `test_0005_same_url_allowed_in_two_cases_not_twice_in_one`
- `tests/test_pipeline.py`: `test_shared_url_in_two_cases_syncs_in_both`; `test_same_local_file_can_be_ingested_into_two_cases`
- `tests/test_parse.py`: `test_worker_result_validates_new_block_fields`
- full suite green (no behaviour change besides identity).

### M2: ZIP completeness + truncated downloads (Part C). Parallel with M3 and M4.
Files: `app/ingest/archive.py`, `app/ingest/pipeline.py` (`member_url`, `_process_archive` ->
`_expand`, `_create_member`, upload ZIP loop, `STATIC_SKIPS`, `REASON_TEXT` for the new ZIP codes),
`app/ingest/status.py`, `app/crtc/client.py`, `tests/test_filetype_archive.py`,
`tests/test_pipeline.py`, `tests/test_crtc_client.py`. Use existing `make_zip` + `FakeSite`.
Acceptance:
- `tests/test_filetype_archive.py`: `test_member_names_fall_back_from_cp437_to_utf8_then_cp1252`; `test_os_junk_members_are_listed_as_junk`; `test_duplicate_member_names_get_distinct_dup_indexes`; `test_encrypted_member_is_password_protected` (replaces `test_encrypted_member_is_skipped`); `test_crc_error_is_a_member_error_not_an_archive_error`
- `tests/test_pipeline.py`: `test_duplicate_names_in_a_zip_get_distinct_rows`; `test_nested_zips_expand_to_depth_3_and_deeper_fails_explicitly`; `test_size_lying_member_fails_alone_and_later_members_get_rows`; `test_archive_children_reconcile_with_expected_members`; `test_existing_member_urls_are_unchanged_for_unique_names`; `test_same_file_in_two_zips_gets_chunks_for_both`
- `tests/test_crtc_client.py`: `test_body_shorter_than_content_length_is_rejected`
- `tests/test_pipeline.py`: `test_truncated_download_is_failed_not_processed`
- `test_zip_bomb_is_refused_and_nested_archive_member_is_skipped` is rewritten as
  `test_zip_bomb_is_refused_whole` (nested archives are now expanded).

### M3: Parsing (Part D worker side, OCR, LibreOffice, tools). Parallel with M2 and M4.
Files: `app/ingest/parse_worker.py`, `app/ingest/parse.py` (runner, `convert_legacy`, timeouts,
env), `app/ingest/tools.py` (new), `app/ingest/filetype.py`, `tests/doc_builders.py` (new: numbered
DOCX with `numbering.xml`, DOCX table, two-sheet XLSX, image-of-text page via PyMuPDF pixmap, PNG,
multi-page TIFF via Pillow, OLE stub bytes), `tests/test_parse_formats.py`, `tests/test_parse_ocr.py`
(new), `tests/test_convert.py` (new), `tests/test_tools.py` (new), `tests/test_filetype_archive.py`
(only the new detection tests; coordinate with M2 by appending at the end of the file).
`pyproject.toml` dev group: add `pillow` (TIFF fixtures only). `reportlab` is not needed (PyMuPDF
builds every PDF fixture).
Acceptance (`[T]` = skips without Tesseract, `[L]` = skips without LibreOffice):
- `tests/test_filetype_archive.py`: `test_images_are_detected_by_magic_bytes`; `test_ole_and_odf_subtypes_are_identified`
- `tests/test_tools.py`: `test_missing_tool_paths_report_unavailable_with_reason`; `test_tool_probe_is_cached`
- `tests/test_parse_formats.py`: `test_pdf_blocks_carry_vertical_position`; `test_docx_auto_numbering_is_recovered`; `test_docx_style_linked_numbering_is_recovered`; `test_docx_table_gives_one_block_per_row`; `test_xlsx_two_sheets_rows_have_sheet_row_and_header_pairs`; `test_xlsx_row_cap_adds_a_note`; `test_html_table_rows_are_blocks`
- `tests/test_parse_ocr.py`: `test_without_tesseract_scanned_pdf_fails_with_install_reason`; `test_without_tesseract_mixed_pdf_counts_pages_needing_ocr`; `test_mixed_pdf_page_2_is_ocr_with_confidence` [T]; `test_png_is_ocred_as_page_1` [T]; `test_multipage_tiff_pages_are_frames` [T]; `test_blank_image_says_ocr_found_no_text` [T]
- `tests/test_convert.py`: `test_missing_libreoffice_is_reported_not_crashed`; `test_legacy_doc_converts_and_parses` [L] (fixture made by converting a DOCX with LibreOffice itself); `test_legacy_xls_converts_with_sheet_rows` [L]
- existing `test_parse_formats.py` XLSX/PPTX tests updated to the new row format.

### M4: Segments, chunks, citations (Part E) + CitationPanel. Parallel with M2 and M3.
Backend files: `app/ingest/segments.py` (new), `app/ingest/chunk.py` (chunker; Block untouched),
`app/ingest/cite.py` (new), `app/agent/retrieval.py`, `app/agent/citations.py`,
`app/agent/tools/search.py`, `tests/test_segments.py` (new), `tests/test_chunk.py`,
`tests/test_cite.py` (new), `tests/test_citations.py`, `tests/test_retrieval.py`. Unit tests build
`Block` lists directly (no parser needed). `retrieval._hit` reads the new chunk columns from M1.
Frontend (owner `frontend-engineer`, after the backend half merges): `frontend/lib/api.ts`,
`frontend/components/CitationPanel.tsx`; check: `npm run lint` and `npx tsc --noEmit` in
`frontend/`, plus a manual look at an old saved answer (falls back) and a new one (shows `cite`).
Acceptance:
- `tests/test_segments.py`: `test_running_headers_and_footers_on_most_pages_are_removed`; `test_bare_page_numbers_are_removed`; `test_paragraph_across_page_break_is_merged_with_page_end`; `test_label_styles_are_recognised` (parametrised: `12.`, `(12)`, `12)`, `para 12`, `12(a)`); `test_dates_and_amounts_do_not_become_labels`; `test_dominant_label_style_wins_over_list_items`; `test_page_positions_restart_on_each_page`
- `tests/test_chunk.py`: `test_short_same_page_segments_merge_with_label_range`; `test_long_segment_splits_at_sentences_keeping_its_label`; `test_chunks_carry_source_and_ocr_confidence`; `test_labelled_chunk_text_keeps_n_dot_prefix`
- `tests/test_cite.py`: `test_labelled_single_range_and_page_range`; `test_positional_form_is_visibly_different`; `test_spreadsheet_row_and_rows`; `test_slide_and_unpaged_forms`; `test_ocr_suffix`
- `tests/test_citations.py`: `test_citation_dict_includes_rendered_cite`
- `tests/test_retrieval.py`: `test_get_paragraphs_still_slices_labelled_documents`

### M5: Integration, report, refresh, scheduling (Part F + end-to-end acceptance). After M2–M4.
Files: `app/ingest/pipeline.py` (`_ingest_bytes` -> segments/chunker/new columns, status rule,
`pages_needing_ocr` note, `REASON_TEXT`, `INGEST_REVISION=3`, `revision_suffix()`, re-chunk of
embedded docs from the store, convert step), `app/ingest/status.py` (`incomplete` list),
`app/ingest/report.py` (new), `app/jobs/refresh.py`, `app/jobs/alert.py` (new), `app/cli.py`,
`app/main.py` (APScheduler job takes the refresh lock), `scripts/run-refresh.ps1`,
`scripts/register-refresh-tasks.ps1` (new), `.gitignore`, `tests/fakes.py` (`fast_parse` calls
the worker's parse functions in-process so it can never drift from the real contract),
`tests/test_acceptance_ingest.py` (new), `tests/test_report.py` (new), `tests/test_refresh.py` (new).
Acceptance:
- `tests/test_acceptance_ingest.py`: `test_hostile_zip_every_member_tracked_and_reconciled` (nested zip, duplicate names, encrypted, CRC-corrupt, `__MACOSX/`, scanned pdf, png, xlsx, legacy .doc; report shows reconciliation OK); `test_two_syncs_give_identical_documents_and_chunks`; `test_numbered_pdf_para_7_spans_a_page_break` (page != page_end, headers/footers gone); `test_pdf_with_dates_and_amounts_gets_positional_citations`; `test_docx_auto_numbering_end_to_end`; `test_docx_table_rows_end_to_end`; `test_mixed_pdf_is_embedded_with_page_2_from_ocr` [T]; `test_partly_scanned_pdf_without_tesseract_is_reported_incomplete`; `test_png_and_tiff_are_ocred_with_pages` [T]; `test_xlsx_two_sheets_cite_sheet_and_row`; `test_legacy_doc_and_xls_embedded_or_skipped_with_reason` (asserts embedded when LibreOffice is present, else skipped `needs_libreoffice`); `test_revision_bump_rechunks_embedded_documents_without_download`; `test_installing_a_tool_reprocesses_needs_ocr_documents` (monkeypatch the probe)
- `tests/test_report.py`: `test_report_counts_per_case`; `test_zip_mismatch_is_an_integrity_problem_exit_1`; `test_interventions_link_with_zero_filings_is_flagged`; `test_numbering_and_ocr_statistics`; `test_clean_case_exits_0`
- `tests/test_refresh.py`: `test_active_scope_is_chatted_plus_open`; `test_refresh_all_exits_nonzero_on_errors_and_listing_failures`; `test_refresh_lock_prevents_overlapping_runs`; `test_alert_posts_counts_only` (MockTransport; asserts no title/URL/text in the body); `test_no_webhook_means_no_post`
- Manual: `powershell -ExecutionPolicy Bypass -File backend/scripts/register-refresh-tasks.ps1 -WhatIf`
  prints both tasks and registers nothing; `run-refresh.ps1 -Scope active` against the dev DB writes
  `logs/refresh-<date>.log` (paste the tail in the PR).

Parallelism summary: M1 first. Then M2 (archive/pipeline-archive/client/status), M3
(worker/parse/tools/filetype), M4 (segments/chunk/cite/agent) run together; the only shared file
is `tests/test_filetype_archive.py` (M2 edits existing tests, M3 appends new ones at the end).
M5 last; it is the only milestone that touches `_ingest_bytes`.

---

## 3. Risks and deferrals

Risks
- **Re-embedding cost.** The revision bump re-chunks and re-embeds every embedded document once
  (local bge-small, CPU). It runs per case as cases are synced, not all at once, so the weekly
  `all` run will be slow the first time. Trigger to revisit: an `all` run longer than ExecutionTimeLimit.
- **OCR time.** ~2–5 s per page on CPU; a 200-page scan is minutes. The worker's own time budget
  plus the page cap keep a single document bounded; the overflow is reported, not hidden.
- **LibreOffice on hostile files.** It is a large C++ attack surface and can follow external links
  while converting. Mitigated by its own Job object, a fresh profile, timeout and output checks;
  not network-isolated. Revisit (firewall rule for `soffice.bin`) before multi-user hosting.
- **OCR quality** on poor scans: confidence < 60 is listed in the report; answers carry `(OCR)`.
- **Header/footer heuristic** can remove a genuine repeated line (e.g. a confidentiality legend in a
  body band). Bands are limited to the top/bottom 12% and > 50% of pages.
- **Member URL change** for non-ASCII, non-UTF-8-flagged names: those rows are re-created once.
- **Job lock and hung runs.** A hung run holds the lock; later runs exit 0 "already running".
  ExecutionTimeLimit kills it; if that recurs, alert on N consecutive "already running".
- Migration downgrade refuses if a URL is shared across cases (by design).

Deferred
- Spec Parts A–B (crawler, DocWebBroker, postback): not ported (decision 1).
- OCR of images embedded in DOCX/PPTX, and of figures inside text-layer PDF pages.
- Language detection beyond `eng+fra`; per-document language choice.
- Table structure in PDFs (rows from ruling lines); PDF tables stay text blocks.
- Registering the Task Scheduler tasks (founder-approved step).
- Webhook payload formats for specific services (Slack/Teams); the POST is plain JSON.
