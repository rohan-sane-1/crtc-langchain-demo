# Security review: hostile-input handling in CRTC ingestion

Date: 2026-11-27. Reviewer: security-engineer. Scope: the uncommitted working tree of `backend/`
(diff against `HEAD`, plus the new untracked files), per the brief. Inputs read:
`docs/team/STATE.md`, `docs/decisions/001-crtc-ingestion-completeness.md`,
`docs/engineering/ingestion-plan.md` sections 1.4, 1.5, 1.8, 1.9 and "Risks".

`pipeline.py` was being edited by another engineer during the review and its line numbers moved
between two reads. Pipeline line numbers below are from the last read; each one also names the
function.

## Verdict

**Not safe to ship as-is.** Two must-fix items:

1. **H2: nested-ZIP entry amplification.** I verified that a 278 KB archive creates 3,006,012
   document rows.
2. **H1: LibreOffice conversion runs unhardened.** It has the user's full privileges, network
   access and default link/macro settings. It switches on by itself as soon as LibreOffice is
   installed, and STATE.md says that install is in progress.

Either harden H1 or ship it behind a default-off flag. Everything else can follow in a later PR.

The ZIP name handling, the decompression-bomb byte budget, the depth limit and the XML entity
defences hold. I tested them (evidence below).

## Must-fix

### H2 (High): nested ZIPs multiply the entry cap; one small filing creates millions of rows
- **Where:** `app/ingest/archive.py:123` checks `max_entries` (500) per `SafeZip` only.
  `ReadBudget` (`archive.py:58-62`) counts bytes, not entries. `pipeline._expand` /
  `_expand_entry` (`pipeline.py` ~576-651 in the earlier read) inserts one `Document` row per
  entry at every level, and `ingest_upload.walk` (`pipeline.py` ~1315-1350) appends one result per
  entry.
- **Exploit:** anyone can file a ZIP on a public CRTC proceeding, or an allowlisted user can upload
  one. Three levels of 500 entries each, with empty leaf files, cost almost no inflate budget.
  Each such archive turns into millions of DB inserts, store writes and progress updates. That
  stalls the sync and the 6-hourly `refresh-all` for hours and bloats `documents`.
- **Verified:** `scratchpad/sec/probe.py` built
  top (12 entries) -> 500 zips -> 500 empty files each, then walked it with the real
  `SafeZip` + shared `ReadBudget` + depth rule. Output:
  `top (download) bytes 278618` / `rows created 3006012 refused 0 bytes inflated 305409624`.
- **Fix:** add `entries: int = 0` to `ReadBudget`. Add `max_total_entries` to `ArchiveLimits`
  (new setting, e.g. 2,000 for one top-level archive and everything nested in it). In
  `SafeZip.__init__`, after `infolist()`, raise `UnsafeArchive("too_many_entries", ...)` when
  `budget.entries + len(infos)` exceeds it, otherwise add the count. Both `_process_archive`
  and `ingest_upload` already share one budget object, so no other wiring is needed. Add a test
  using the structure above.

### H1 (High): LibreOffice converts hostile files with full user rights, network, and default settings
- **Where:** `app/ingest/parse.py:381-446` (`convert_legacy`), wired at `pipeline._ingest_bytes`
  (~439-466). It is enabled whenever `tools.libreoffice_status()` finds `soffice`
  (`config.py` `_tool_default` probes Program Files and PATH automatically).
- **What the code does (verified by reading):** a fresh profile directory with no settings
  written, so LibreOffice defaults apply. A Job object that limits only memory and process
  count. A scrubbed env, a timeout and output checks. It does **not** restrict file-system
  access, network access or token privileges. It does not set macro/link-update policy and does
  not check the version.
- **Exploit paths (class known from document-conversion services; not reproduced, because
  LibreOffice is not installed here):**
  - (a) An ODT with a linked section, an OLE link or a linked image pointing at `file:///...`
    (e.g. `backend/.env`, `%USERPROFILE%\.ssh\*`) or at an internal URL. If links update on load
    in headless mode, the content lands in the exported DOCX. It is then indexed and returned in
    chat answers to every user: a local file read and SSRF from the sync host.
  - (b) A Calc file with `WEBSERVICE()`/DDE formulas, if it is recalculated on load.
  - (c) Any LibreOffice memory-corruption CVE (several per year) gives code execution as the
    user who runs the backend.
  - Related: `filetype.odf_kind` (`filetype.py:209`) accepts any `text-*` subtype. That includes
    `text-master`, master documents whose whole purpose is linking to external sub-documents.
- **Fix (all of these, or gate the feature off):**
  1. Before launch, write `profile/user/registrymodifications.xcu` into the fresh profile with:
     macro security level Very High and `DisableMacrosExecution=true`;
     `BlockUntrustedRefererLinks=true`; Writer and Calc link update mode "never"; Calc
     recalculation on load "never" for OOXML, ODF and Excel 97. Test each key against the
     installed version.
  2. Block outbound network for `soffice.bin`. On Windows, add an outbound firewall rule; this
     is an install step, and the plan's own "Risks" section already proposes it. On POSIX, use
     `unshare -n` / bwrap.
  3. Refuse to run below a minimum version. `tools._soffice_probe` already parses the version;
     require at least 24.8.4, which fixes CVE-2024-12425/12426, the conversion-server file-write
     and env-exfiltration bugs.
  4. In `odf_kind`, accept only exactly `text`, `spreadsheet` and `presentation`.
  5. Add an integration test: a canary ODT that links `file:///<tmp>/canary.txt` and
     `http://127.0.0.1:<port>/`. Assert that the canary text is absent from the output and the
     listener got no request.
- **Short-term alternative:** add `kb_enable_libreoffice: bool = False` and have
  `libreoffice_status()` report "disabled" until steps 1-5 are done. Files then get
  `needs_libreoffice` (skipped), which the decision record already reports honestly.

## Should-fix

### M1 (Medium): the parser sandbox is a resource limit, not privilege isolation
- **Where:** `parse.py:99-175` (`_WindowsJob`) and `parse.py:228-297` (`_run_sandboxed`).
- **Issue:** the worker (MuPDF), Tesseract/Leptonica and LibreOffice all parse attacker bytes
  under the interactive user's full token. There are no `JOB_OBJECT_UILIMIT_*` limits (clipboard,
  desktop), no low-integrity or restricted token, and no network block. "The worker never writes
  to disk" is a property of the code, not something the OS enforces. A memory-corruption bug in
  MuPDF or Leptonica therefore owns the account, including the `.env` with the session secret
  and API keys.
- **Fix:** launch children with a restricted, low-integrity token (`CreateRestrictedToken` +
  `SetTokenInformation(TokenIntegrityLevel, Low)`, or an AppContainer). Add
  `JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION` and the UI limits. Block outbound network for the
  worker's python.exe and tesseract.exe. This is acceptable for a single-user local machine;
  **required before any shared or hosted deployment**. The plan's Risks section already records
  this for LibreOffice; it applies equally to the worker.

## Low

- **L1: DOCX numbering label amplification.** `parse_worker.py:472-475` (`_small_int` allows
  8-digit starts) together with `parse_worker.py:447-450` (`_to_letters`) turns
  `start=99999999` + `lowerLetter` into a 3.8 MB label on every numbered paragraph. The damage is
  bounded: I verified that 3 paragraphs give `ParseFailed too_much_text` and 3,000 paragraphs
  give `too_large`, both in 0.4 s through the real Job sandbox. Memory is capped by the Job.
  Fix: clamp `start`/`startOverride` to 0..10,000 and cap letter labels at 10 characters.
- **L2: unbounded parent read of worker stdout.** At `parse.py:287`, `proc.communicate()` buffers
  all stdout in the API process before the `MAX_OUTPUT_BYTES` check at `parse.py:321`. Only a
  compromised worker can abuse this, by streaming gigabytes until the timeout. Fix: read stdout
  in a loop and kill the job once it passes `MAX_OUTPUT_BYTES`.
- **L3: tool path fallback.** `config.py` `_tool_default` falls back to `shutil.which()`. On
  Windows that searches the current directory and every PATH entry, several of which are
  user-writable here, and it can return a `.bat`/`.cmd`. CreateProcess runs those through
  cmd.exe. Attackers do not control our argv (temp paths, fixed names), so this is hardening.
  Fix: on Windows accept only an absolute path ending in `.exe`; no `which()` fallback.
- **L4: control characters in member names.** `decode_name` output is stored raw in
  `member_path` (`pipeline._expand_entry`, `mpath = f"{path}/{entry.name}"`) and returned in
  upload results (`walk`, `name = f"{prefix}{entry.name}"`). Bidi overrides (U+202E) and newlines
  can spoof extensions in the UI and forge lines in logs. React escapes HTML, so there is no XSS.
  Fix: strip Unicode `Cc`/`Cf` characters and cap the length at 1,000 for `member_path` and
  display names.
- **L5: document text and URLs can reach logs.** `pipeline._guarded` (`log.exception`) and
  `runner.py:67,95` log full tracebacks. A SQLAlchemy `DBAPIError` message includes bound
  parameters (chunk text, source URLs with query strings), and `db.py:8` does not set
  `hide_parameters=True`. This predates the change. Fix: `create_async_engine(...,
  hide_parameters=True)`.
- **L6: robots.txt is not untouched.** `client.py:201-208,292-295` add the
  `KB_ROBOTS_EXCEPTIONS` bypass. Decision 001 sanctions it and the default is empty. Two
  weaknesses: matching is a raw string prefix on `host+path`, so an entry without a `/` after
  the host also matches longer hostnames; and the path is not normalised (percent-encoding, `..`).
  Fix: split each entry into an exact host plus a path prefix that must start with `/`. Compare
  against `posixpath.normpath(unquote(path))`. Log the exception at WARNING. HTTPS-only, the host
  allowlist, the public-IP check and manual redirects are unchanged (`client.py:107-142`).

## Alert webhook design (plan 1.8; `app/jobs/alert.py` does not exist yet)
- The planned payload field `integrity_problems` is a `list[str]` from `integrity_problems()`.
  Those strings name cases, reasons and possibly URLs. **Send a count, not the list**, or the
  "counts only" rule is broken.
- Validate `https://` in a pydantic validator at settings load, not only at send time. Use
  `follow_redirects=False`.
- Never log `str(exc)` from httpx, because its messages embed the URL, and Slack/Teams URLs are
  bearer secrets. Log `type(e).__name__` only. Keep the URL in `.env` only.

## Verified as sound
- **Zip-slip:** `_bad_name` runs on both the raw and the decoded name (`archive.py:91-97,131`).
  Probe: `../a`, `a/../b`, `/abs`, `C:x` and `\\srv\s` were all refused `path_traversal`.
  Member names are never used as paths: originals are stored by SHA-256, and the worker gets
  `store.path_for(sha)` (`pipeline._ingest_bytes`). LibreOffice gets the fixed name `in.<ext>`.
- **Declared-size lies:** I patched a 2 MB member to declare 1,000 bytes. `read()` raised
  `MemberError corrupt_member: BadZipFile`, because zipfile caps output at the declared size.
  The real-bytes cap and ratio check in `read()` (`archive.py:166-181`) back this up.
- **Shared byte budget and depth:** one `ReadBudget` is shared across levels (`_ExpandCtx.budget`;
  `ingest_upload` `budget`). Depth `>= kb_max_zip_depth` refuses `nesting_too_deep` in both
  `_expand_nested` and `walk`, which allows 3 archive levels in total.
- **XML:** defusedxml with `forbid_dtd=True` on every part. Through the real sandbox, a billion-laughs
  `document.xml` and an external entity `file:///c:/windows/win.ini` both returned
  `ParseFailed malformed`. Part size and ratio are checked in `_open_part`; nesting is capped by
  `MAX_NESTING` and depth 8.
- **Argument injection:** every subprocess call uses a list argv with no shell. Tesseract `-l` is
  regex-validated in both `tools.py:25,102` and `parse_worker.py:106,116`. The tool paths come
  from operator config, not from documents.
- **Process tree:** the child starts `CREATE_SUSPENDED`, is assigned to the Job, then resumed.
  `KILL_ON_CLOSE` plus `TerminateJobObject` on timeout or exit, and no breakaway flag, so
  `soffice.bin` and `tesseract.exe` die with the job. POSIX uses `start_new_session` + `killpg`.
- **LibreOffice output:** exactly one regular file, a size cap, and `detect_type` must equal the
  target (`parse.py:438-445`). The converted bytes are not stored.
- **Truncated downloads:** `client.py:398-403` checks only when the body is not content-encoded.
  The error text carries no URL.
- **Tests:** `uv run pytest -q tests/test_filetype_archive.py tests/test_parse.py
  tests/test_convert.py tests/test_crtc_client.py` gave `105 passed, 2 skipped`.

## Open questions (not verified)
- **Q1:** neither Tesseract nor LibreOffice is installed on this machine (`which` and the Program
  Files paths are both absent). So OCR rasterisation, per-page timeouts, the 60 MP cap and multi-
  frame TIFF behaviour are reviewed by reading only. One point needs a run: the Job's
  `JobMemoryLimit` (1,536 MB) is shared by the worker, which holds up to a 180 MB pixmap plus its
  PNG, and by Tesseract. Large pages may fail OCR as "ocr error". That is safe, but should be
  measured.
- **Q2:** with a fresh profile in `--headless` mode, does LibreOffice update links or recalculate
  on load? The H1 canary test answers this. Until it passes, treat the answer as "yes".
- **Q3:** on POSIX, `RLIMIT_AS` = 2,048 MB may stop `soffice` from starting at all. That is a
  functional problem, not a security one.
- **Q4:** shared content: any allowlisted user can upload into any case, and every user's chat
  then sees it. That allows cross-user prompt injection and content poisoning. Is that the
  intended trust model? (Product decision; this predates the change.)
