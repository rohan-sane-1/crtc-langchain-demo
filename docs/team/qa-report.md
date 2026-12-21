# QA report, 2026-11-26

Method: full backend suite (throwaway Postgres DBs only, via conftest), alembic on a scratch DB (dropped), tsc, `next build --webpack` in a scratch copy, Playwright (t1-t13 plus new q1/q2) against a mock API on :3100/:8001. No request to crtc.gc.ca. Dev DB, :3000 and :8000 untouched.

## Results
- Backend: 442 passed before, 454 passed after fixes (12 new tests in `backend/tests/test_qa_regressions.py` and `test_crtc_cases_db.py`).
- Alembic 0001-0004: upgrade, `alembic check` (no drift), downgrade to base, upgrade again all clean.
- tsc clean; production build OK.
- Browser: t1-t13 pass except t2 "auto-scroll gap", t6 "badge polling", t7 "per page 50". All three are stale test expectations (new sticky composer leaves 160 px by design, mock poll timing, extra filters left in URL), not product bugs. q2 (new, 9 checks) all pass.

## Fixed (with regression test)
1. HIGH `backend/app/ingest/filetype.py:83` detect_type looked for `%PDF-` before the ZIP magic. A ZIP whose first member is stored (not deflated) PDF was classed as a PDF, so uploads and CRTC archives were refused as `type_mismatch: claimed zip, detected pdf`. Test: `test_zip_whose_first_member_is_a_stored_pdf_is_a_zip_not_a_pdf`, `test_upload_of_zip_with_stored_pdf_is_ingested`.
2. HIGH `backend/app/crtc/cases.py` refresh_cases: after a failed list fetch (Cloudflare 403, 429, outage) every GET /cases (each debounced keystroke) re-sent the request, each queued behind the 5 s limiter and the global lock. Added a 5 minute failure cooldown. Test: `test_failed_refresh_is_not_retried_within_cooldown`.
3. MED `frontend/app/cases/page.tsx` text boxes were overwritten from the URL after each debounced push, eating keystrokes typed at about 250 ms cadence ("rogers wireless" became "rgr wrls"). Verified before and after in the browser.
4. MED duplicate New chat on double click, and no error when creation fails (`components/AppShell.tsx`). Now guarded and shows an error.
5. MED swallowed `/cases/{id}` failure, and any non-404 `/chats/{id}` failure, left the chat page on a skeleton forever (`app/chat/[id]/page.tsx`). Now shows an alert.
6. MED expired session mid-use showed "Not authenticated" in panels; now redirects to /login (`lib/api.ts`, `lib/sse.ts`).
7. LOW ChatPanel: history load failure was silent; an SSE stream that ends with no final/error event ended silently. Both now show a message.

## Open (not fixed; reason)
- MED No rate limit or semaphore on `GET /cases/{id}/kb-check` (`routes/sync.py:140`); each call spends CRTC requests (shared limiter keeps spacing, but a loop of calls can queue minutes of requests). Needs a product call on limits.
- MED List fetch (`fetch_case_list`) still retries 429/5xx up to 3 times with backoff because `client.fetch` is not in blocked mode; owner rule says 429 = blocked, no retry. Changing it touches robots semantics for the list URL; decide first.
- MED Uploads are fully buffered to disk by the multipart parser before the 413 size check (`routes/sync.py`); only an authenticated user can do it. Fix needs a Content-Length or ASGI-level limit.
- MED `ALLOWED_EMAILS` empty means any verified Google account can sign in (`routes/auth.py:47`); sessions are not re-checked against the allowlist. Config and product decision.
- MED Citation ids restart at c1 every turn; if the model reuses an older [cN] it maps silently to a different passage. Prompt forbids it, code does not detect it.
- LOW Citation check treats any short uncited line without end punctuation as a heading (`agent/citations.py:_is_heading`); a short uncited claim passes.
- LOW Duplicate member names inside one CRTC ZIP violate the unique `source_url` and fail the whole archive as `internal_error` (`ingest/pipeline.py:_create_member`).
- LOW `chat_limiter.hit` runs before the "still answering" 409, so rejected retries use quota; `sync_limiter` also counts requests for unknown case ids.
- LOW `_wrap` in `agent/tools/search.py` strips only the exact lowercase `</source_text>`; case variants and `>` in titles are not neutralised (prompt-injection hardening).
- LOW `useRequireUser` leaves a skeleton forever on non-401 errors; `logout` failure is unhandled; KB panel keeps a stale error after a later successful poll; picking a case with no `chat` param leaves an orphan empty chat if PATCH fails.
- LOW `structured.warnings` still never shown (the generic amber alert covers it); product call.
- LOW `jobs/refresh.py` docstring still says "~1 request/second".

## Not tested
- Real Google login, real LLM turns and the real Gemini fallback (no credentials, no spend).
- Anything against the live CRTC site (forbidden). Two real concurrent syncs were checked only through the shared-client singleton and a spacing test.
- The LangGraph Postgres checkpointer tables (created at runtime, not by alembic).
- The scheduled refresh job end to end.
