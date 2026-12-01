# 001: CRTC ingestion completeness (handoff spec vs. our pipeline)

Date: 2026-11-27. Decided by the founder ("implement what you think") on the recommendations below.
Inputs: Step 0 audit (in the conversation), the handoff spec `IMPLEMENTATION_SPEC.md` and reference
`crtc_ingest.py` (attached by the founder; not in the repo), live checks run 2026-11-27.

## Live checks (2026-11-27, honest UA, 5 s between requests)

| Question | Result |
|---|---|
| robots.txt on applications.crtc.gc.ca | Still `Disallow: /DocWebBroker/`, `/listes-lists/interventions/`, `/listes-lists/public-proceedings/` |
| Does `/21/data` page or truncate big proceedings? | **No.** 2023-138: 728 rows / 1,290 files in one 842 KB response (only key: `data`). 2019-57: 608 rows / 1,042 files. Cap is 40 MB. |
| Do French-only filings appear in `dcEn`? | **Yes.** `dcEn` and `dcFr` list the identical DMID set in all three cases checked (2026-259, 2023-138, 2019-57). No French gap. |
| Is `services.crtc.gc.ca` involved? | **No evidence.** 0 of 15,170 stored links use it. |
| Is a document URL shared by several cases? | **Yes: 814 URLs** (32 of them TransferToWeb ZIPs), up to 57 cases each. `documents.source_url` is globally unique, so the second case to sync such a URL fails. |

## Decisions

1. **robots.txt and Cloudflare stay respected.** No HTML crawler, no `DocWebBroker` downloads, no
   postback replay. Spec Parts A–B are not ported; our JSON listing already enumerates every filing.
   Blocked documents stay `blocked` with a reason and are counted in the report. Paths to them:
   manual upload (built) or written CRTC permission (`KB_ROBOTS_EXCEPTIONS`).
   *Amended 2026-12-01: the CRTC-permission path is not pursued (no contact with the CRTC in this
   project). Blocked documents are shown as "On the CRTC site" with a link, not as errors; adding a
   copy by hand stays optional. `KB_ROBOTS_EXCEPTIONS` stays empty.*
   *Superseded for `/DocWebBroker/` on 2026-12-01 by [decision 006](006-fetch-docwebbroker.md): the
   filings' files are fetched despite robots.txt. Cloudflare is still never bypassed.*
2. **Document identity is per case**: unique `(case_id, source_url)`, not `source_url`.
3. **ZIP handling** gets spec Part C behaviour: duplicate names kept apart, nested ZIPs expanded
   (max depth 3), an unsafe member no longer aborts the rest silently, `expected_members` recorded
   and reconciled, cp1252 fallback for member names.
4. **Parsing (Part D)**: keep PyMuPDF (AGPL already accepted in `pyproject.toml`) instead of
   pdfplumber; add per-page OCR (Tesseract `eng+fra`, rasterised with PyMuPDF), images and multi-page
   TIFF via OCR, legacy `.doc/.xls/.ppt`/ODF via LibreOffice headless. Missing system tools give
   `skipped`/`failed` with an "install X" reason, never a crash or silent drop.
5. **Citations (Part E)**: page AND paragraph, e.g. `p. 4, ¶12`. Unnumbered documents use the
   visibly different positional form `p. 4, paragraph 3 (position on page)`. Spreadsheets
   `<sheet>, row N`. OCR text appends `(OCR)`.
6. **Report and alerting (Part F)**: a `report` CLI command; integrity problems exit 1.
7. **Scheduling**: Windows Task Scheduler runs `cli refresh-all` (not `run.sh`/`flock`, which this
   machine lacks). Scope `active` (chatted cases + open cases) every 6 h; `all` weekly. Alerts: a
   log file plus an optional webhook URL in config; a non-zero exit is visible in Task Scheduler.

## Consequences
- The ~30% of documents behind robots.txt and ~15% behind Cloudflare remain unread by automation.
  This is deliberate and is reported, not hidden.
- Tesseract and LibreOffice become system dependencies on the machine that runs the sync.
