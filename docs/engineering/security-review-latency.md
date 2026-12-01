# Security review: chat latency changes (decision 005)

Date: 2026-11-30. Reviewer: security-engineer. Scope as briefed (messages.py cancel/_active/
rate-limit reorder/stopped/kb_coverage/turn_timing, context.coverage_line, prompts.py,
patch_tool_calls.py, breaker.py, crtc/record_cache.py, scripts/latency_probe.py,
scripts/langsmith_latency.py, frontend ChatPanel.tsx).

**Verdict: safe to ship for the current single-worker deployment.** There are no critical or high findings.
Two medium/low robustness items are worth fixing soon (M1, L1).

Ran: `cd backend && uv run pytest -q tests/test_messages_api.py` -> `9 passed in 5.96s`
(this includes `test_cancel_is_owner_checked`, which returns 404 for another user's chat, and
`test_cancel_with_nothing_running_is_204`).

## Findings

### M1 (medium): concurrent cancel requests hold DB connections and can stall the stopped-save
`backend/app/routes/messages.py:185,197`. `_own_chat` runs a SELECT on the request session, which
autobegins a transaction and keeps a pool connection checked out. The handler then waits for
`asyncio.wait({task}, timeout=5)` while still holding that connection. The engine uses default
pool settings (5 + 10 overflow, `backend/app/db.py:9`). One user can fire about 15-30 parallel cancels at a
running turn (the limiter allows 30/60 s). That exhausts the pool, and the cancelled turn's
`_save_answer` (line 366) then waits for a connection. As a result, every user's DB access stalls
for up to 5 s per burst, and the burst can be repeated each minute.
Fix: release the connection before waiting (`await session.close()` or `await session.commit()`
right after `_own_chat`). Optionally, return 202 at once if the task is already cancelling
(`task.cancelling()`), so that only one waiter exists per turn.

### L1 (low): busy-check TOCTOU allows two concurrent turns on one chat
`messages.py:141` checks `_active`. Then `await session.commit()` (line 156) yields before
`_active[chat_id] = task` (line 164). Two simultaneous POSTs, which only a scripted client can
produce, both pass the check. Both then run on the same checkpointer thread, which interleaves or
corrupts the history of that user's own chat. The first task's `finally` (line 382) also pops
`_active` unconditionally and so removes the second task's entry, which makes the second turn
impossible to Stop. The cost is still bounded by `chat_limiter`, and the harm stays within the
user's own chat. This check-then-set gap existed before this change.
Fix: reserve the slot synchronously right after the check, for example `_active[chat_id] = None`
as a placeholder, and release it on early error. In `finally`, use the same identity check as
`_done`: `if _active.get(id) is asyncio.current_task(): pop`.

### L2 (low): unlimited 409 responses after the reorder
`messages.py:140-142`. A busy chat now rejects before the limiter runs, so 409s are unmetered.
Each one costs an auth lookup and one SELECT and nothing else, and no LLM or CRTC work happens.
This is acceptable. If abuse is seen, add a cheap per-user limiter on rejects.

### Info: user-typed `<kb_coverage>` tags
The question is appended after the app's prefix (line 329). A user can type a fake
`<kb_coverage>` line, and the prompt says "use the most recent one" (`prompts.py:8`). This only
misleads that user's own answer, so no fix is needed. If wanted, strip or escape `<kb_coverage` in
`question`.

## Verified OK
- Cancel authz: `_own_chat` runs before any `_active` lookup. Another user's chat and a non-existent
  chat both return 404, so the response does not reveal whether a chat exists. Chat ids are UUIDs.
- Cancel spam: the per-user limit is 30/60 s and only applies after the ownership check. Cancel is
  idempotent (204).
- Queue auto-send: every queued send is a normal `POST /messages`, which is rate-limited
  server-side. The client retries a 409/429 once after 1 s and then gives up
  (`ChatPanel.tsx:308-334`). Queued text is rendered as a JSX text node, not as HTML.
- Coverage-line injection: `coverage_line` (`context.py:33-84`) outputs only `int()`-cast counts
  and fixed strings. `record_state` is only compared and never interpolated. No titles, filers,
  reasons or source errors reach the prompt.
- turn_timing log (`messages.py:378-381`, `timing.py:88-97`): kind, ok, durations, counts and
  model names only. It contains no user id, chat id, question or answer. Breaker logs contain the
  model name and exception class only (`breaker.py:206-208`).
- `patch_tool_calls.py`: it only inserts fixed error ToolMessages and adds no external content.
- record_cache: the key is a sha256 of the case's notice_number, source_url and document_links
  (`record_cache.py:37-41`), so two different cases cannot share an entry. Only `listing_ok`
  listings are cached. `sign_listing` returns a copy and `RecordDoc` is frozen, so callers cannot
  mutate the cached entry. All fetching goes through `records.list_record_documents` /
  `sign_listing` with the passed `CrtcClient`, so the robots, HTTPS and SSRF rules stay in force.
  The cache holds public-record data only.
- Scripts: neither script prints the API key. `backend/scripts/out/` is git-ignored
  (`git check-ignore` confirms this at `.gitignore:35`). The probe output contains answer text
  from public filings, and the probe uses random user ids.
