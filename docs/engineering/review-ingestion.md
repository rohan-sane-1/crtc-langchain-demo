# Review: ingestion-completeness change set vs. the build plan

Date: 2026-11-27. Reviewer: tech-lead. Scope: `git diff HEAD -- backend frontend` plus untracked
ingestion files, checked against `docs/engineering/ingestion-plan.md`. Decisions 001 and 002 are
not reopened. The founder's own earlier changes (routes, UI, `routes/documents.py`) are out of
scope; none of them breaks the new work. Order: correctness, then security, then simplicity.
Pipeline line numbers are from the working tree on 2026-11-27.

## Verdict

The plan is substantially delivered. Two must-fix items, both in the report or integrity path.
Neither touches data safety. Both are small.

## Must-fix

### MF1: a nested ZIP that later fails raises a false, permanent ZIP MISMATCH (exit 1 and an alert)
- **Where:** `app/ingest/pipeline.py:753-756` (`MemberError`), `:773-776` (type mismatch),
  `:778-783` (`nesting_too_deep`) and `:786-791` (`UnsafeArchive`). Each marks a former
  container row `failed` but leaves its old `expected_members`. Its children are not added to
  `ctx.seen`, so `_process_archive` deletes them (`:666-669`). `app/ingest/report.py`'s `zip_q`
  reconciles every row with `expected_members IS NOT NULL`, whatever its status.
- **Verified** with a scratch test using the real fixtures. Sync 1: an archive containing
  `inner.zip` (2 PDFs) gives `integrity_problems == []`. Sync 2: `inner.zip` now holds
  `../evil.pdf`. Output:
  `inner DocumentStatus.failed unsafe_archive: path_traversal 2` /
  `['2026-8: ZIP reconciliation MISMATCH (archive lists 2 files, 0 rows stored)']`.
  This stays until the member changes again, so every 6-hourly run would exit 1 and alert.
- **Fix:** in the four paths above, write `expected_members=None` when a member does not end as
  an expanded container. As a backstop, have `zip_q` reconcile only `parent.status == 'embedded'`.
  Add the scenario above as a pipeline test.

### MF2: the report silently shows pre-revision rows as "0 segments" and leaves their archives out of "ZIPs N/N"
- **Confirmed on the dev DB:** case `202604032` is `closed`, has no chat, and its fingerprint has
  no `#r3`. It holds 5 embedded `archive_member` rows with `ingest_revision` and `n_segments`
  NULL, and 2 archives with `expected_members` NULL. So `segments` sums to 0
  (`report.py`, `func.sum(D.n_segments)`). The 2 archives are not in "ZIPs 22/22 reconcile":
  that line claims more than was checked. The case is outside `active`, so only the weekly `all`
  run (or `sync --reprocess`) will re-chunk it.
- **Severity:** a warning, not an integrity problem. The rows are valid and searchable, and
  `_cite_fields` (`retrieval.py`) renders their legacy citations. This is the expected state
  between a revision bump and the next sync of that case.
- **Fix:** add per-case and total `stale_revision` counts: embedded counted rows with
  `ingest_revision IS DISTINCT FROM INGEST_REVISION`, plus archives with `expected_members` NULL.
  Print one warning line, e.g. "N documents in M cases on an older ingest revision (not
  reconciled; fixed by the next `--scope all` run or `sync <notice> --reprocess`)". Optional:
  make it an integrity problem only if a case stays stale for more than 8 days, i.e. after a
  weekly `all` run should have fixed it.

## Should-fix (not blocking)

1. **`ingest_upload` has its own walker** (`pipeline.py:1335-1370`) instead of reusing `_expand`,
   which plan 1.4 asked for. Today the limits match. One `ReadBudget` is shared (`:1260`, `:1360`).
   The depth rule is the same, and so are the per-member outcomes (`skip_outcome`, `parse_reason`).
   Verified: a 3x40x40 nested bomb gave `SYNC rows 1964` and `UPLOAD files 1914`, with 34
   nested ZIPs refused `too_many_entries_total` in both.
   Divergences:
   - Upload containers get no row, no `expected_members` and no reconciliation.
   - Junk or refused upload members exist only in the HTTP response, never as rows.
   - A nested ZIP in an upload skips `check_type`.

   The risk is drift: the next limit change lands in one walker only. Extract the shared
   per-entry decision, or record upload containers.
2. **The H2 cap is tested only with a test-local walker** (`tests/test_filetype_archive.py:316-341`),
   not through `_expand` or `ingest_upload`. Add both (the scratch probe above is a template).
3. **`_archive_limits` (`pipeline.py:573-580`) omits `max_total_entries`.** It works only through
   `ArchiveLimits`' `default_factory`, which reads settings (`archive.py:52-65`). Pass
   `max_total_entries=s.kb_max_zip_total_entries` explicitly so the next engineer can see it.
4. **`pipeline.py:474-476`:** a PDF whose text falls under 50 chars only after cleaning, but
   which has `pages_needing_ocr > 0`, is stored as `empty`, not `needs_ocr`, so the report
   under-counts "needs OCR". A tool install still reaches it (`empty` is not a static skip).
5. **Alerts:**
   - `cli.py` `report --case N` sends the notice number as the webhook `scope`. That contradicts
     `alert.py:3` ("never ... notice numbers"); send `"case"` instead.
   - The https check runs only at send time (`alert.py:44`). The security review asked for a
     settings validator.
6. **Tool probes are cached per process** (`tools.py:109-116`), so the API process sees a new
   Tesseract only after a restart. The CLI or Task Scheduler path is fine. Worth one line in
   the runbook.
7. **Minor:** an empty `.txt` member is recorded as `type_mismatch: claimed text, detected
   unknown` (seen in the probe). `empty` would be clearer.

## Plan contract checks

| Check | Result |
|---|---|
| Member URLs unchanged for unique names | Pass. `pipeline.py:403-408` keeps the HEAD scheme; `test_existing_member_urls_are_unchanged_for_unique_names`. Caveat: `clean_display_name` runs before hashing, so names with control characters re-hash once (acceptable, same class as plan risk). |
| `get_paragraphs` `N. ` contract | Pass. `chunk.py` `_render`: split pieces and a sub-label that starts a chunk get `N. ` (`force_prefix` / `prev is None`). `retrieval.py` `_PARA` slicing unchanged. |
| `revision_suffix()` on tool install | Pass. `pipeline.py:136-142`. `libreoffice_available()` honours `KB_LIBREOFFICE_ENABLED` (`tools.py:142`, decision 002). `refresh.py` forces a sync when `rules_stale`. |
| Partly scanned PDFs incomplete | Pass. `status.py` `incomplete` list and `complete=False`; report `needs_ocr` overlay; `embedded_stale` re-parses when `pages_needing_ocr > 0`. |
| 50-char rule, every format | Pass. `pipeline.py:474` after `build_segments`, for all kinds (see should-fix 4). |
| Webhook counts only | Pass. Whitelisted body (`alert.py:46`), `integrity_problems` is an int, no redirects, URL never logged (see should-fix 5). |
| Refresh lock shared by CLI and APScheduler | Pass. `RefreshLock` is taken inside `refresh_all_cases`; `main.py` schedules that same function. |
| Exit codes (plan 1.8) | Pass. `refresh.py` `exit_code`: `already_running` gives 0; errors or listing failures give 1. `report` gives 1 on integrity problems. |
| Manual: `register-refresh-tasks.ps1 -WhatIf` | Pass. Ran it: both tasks printed. `Get-ScheduledTask 'CRTC KB*'` returned nothing. |
| Manual: `run-refresh.ps1 -Scope active` | Log present: `backend/logs/refresh-2026-11-27.log` ends `run-refresh end (refresh=0, report=0)`. |

## Acceptance list

Every test the plan names exists. The two intentionally replaced tests are gone, as planned.

Stub-based tests are labelled as such:
- The `test_acceptance_ingest.py` header and docstrings mark the `fake_tools` stubs.
- `[T]` tests skip with the plan's reason.
- `fast_parse` skips only the sandbox; the parser and validation are real (`fakes.py:225-228`).

Real OCR and real LibreOffice conversion remain unverified on this machine (tools absent;
8 skips), as the plan expected.
