# Step 0 audit: current ingestion pipeline vs. handoff spec failure modes (2026-11-27)

Paths are relative to `backend/`. See `docs/decisions/001-crtc-ingestion-completeness.md` for the
decisions taken on these findings.

| # | Failure mode | Applies? | Evidence | Fix |
|---|---|---|---|---|
| F1 | Crawl too shallow | No | No crawl: filings come from `/21/data` JSON per case (`app/crtc/records.py:278-283`, `156-208`). Risk: a wrong `f=` key returns `{"data":[]}` HTTP 200, identical to "no filings" (`records.py:120-130`). | Report: flag cases with an interventions link but zero filings. |
| F2 | Postback pagination | No (verified live) | JSON endpoint returns all rows in one response. | n/a |
| F3 | Extension filtering | No | DMID URLs kept (`records.py:189`); unknown links become `notice` (`records.py:214-227`). | n/a |
| F4 | Single host | No (code) / access issue | Allowlist `*.crtc.gc.ca` (`app/crtc/client.py:103-105`). crtc.gc.ca/www are Cloudflare-blocked; recorded `blocked`. | Not a crawl fix; manual upload / CRTC permission. |
| F5 | Case marked done | Partly | Fingerprint diff re-lists each sync (`app/ingest/pipeline.py:801-827`), but scheduled refresh is off by default (`app/config.py:84`) and scope is chatted cases only (`config.py:86`, `app/jobs/refresh.py:24-27`). | Scheduling + scope `active`/`all`. |
| F6 | ZIP contents merged/partial | **Yes** | (a) member URL = hash of name: duplicate names collide (`pipeline.py:303-305`); (b) nested ZIPs skipped `nested_archive` (`pipeline.py:327-332`); (c) a size-lying member aborts the loop: later members get no row (`pipeline.py:516-520`); (d) archive marked `embedded` with no member reconciliation (`pipeline.py:532-545`); names decoded cp437 only. | Spec Part C. |
| F7 | Silent drops | Mostly no | `_guarded` records `internal_error` (`pipeline.py:563-574`). Exceptions: invalid listing rows only counted (`records.py:163-198`); >5,000 docs truncated with a count (`records.py:308-310`); failure-to-record leaves the old status (`pipeline.py:573-574`). | Report lists them. |
| F8 | Scanned PDFs / images | **Yes** | No OCR. Fully scanned -> `failed: needs_ocr` (`app/ingest/parse_worker.py:107-108`). **Partly scanned PDF -> `embedded` with scanned pages missing**, only a `note` (`pipeline.py:362-367`). Images, OLE `.doc/.xls`, ODF -> `skipped: unsupported_type` (`app/ingest/filetype.py:30`, `pipeline.py:333-339`). | Part D (OCR, LibreOffice). |
| F9 | Cron environment | **Yes** | In-process APScheduler, disabled by default (`app/main.py:29-43`); errors only logged (`refresh.py:55-61`); `cli refresh-all` always exits 0 (`app/cli.py:62-63`); no alerting. Windows host: no `flock`. | Task Scheduler + exit codes + alerts. |
| F10 | Chunk ID collisions / paragraph identity | No for IDs, partly for paragraphs, **plus a new bug** | Chunk ids autoincrement per document; delete-then-insert (`pipeline.py:247`). Paragraph-aware chunking exists (`app/ingest/chunk.py`). Missing: `page_end`, `(12)`/`12)`/`12(a)` labels, DOCX auto-numbering (`parse_worker.py:147-159`), one segment per table row (DOCX cells become separate blocks). **`documents.source_url` is globally unique (`app/models.py:150`) but 814 URLs are shared by several cases.** | Parts D-E; migration to unique (case_id, source_url). |
