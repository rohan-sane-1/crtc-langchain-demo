# Review: chat latency M0-M5 (decision 005)

Reviewer: tech-lead. Date: 2026-11-30. Scope: the M0-M5 files listed in the brief (uncommitted).
Order: correctness, security, simplicity. **MUST** = fix before calling M5 done; **SHOULD** =
fix soon; **NIT** = optional.

## Verdict

**Approve with must-fixes.** The structure is sound: per-call timeouts with failover owned by us,
a breaker that is small and readable, a DB-only coverage line instead of a live CRTC fetch,
single-flight listing cache that still goes through `CrtcClient`, per-batch embedder lock, and a
real cancel endpoint. Three correctness gaps in the turn lifecycle need fixing before M5 is called
done. One required live check (long streamed answers vs the 12 s timeout) has not been done.

Ran: `cd backend && uv run pytest -q tests/test_breaker.py tests/test_agent_graph.py
tests/test_embed_batching.py tests/test_m2_no_crtc_in_turn.py tests/test_messages_api.py` ->
`38 passed in 12.03s`. Ruff on the reviewed files: 10 findings, all pre-existing B008/BLE001.
Extra check (scratchpad script, not committed): a checkpoint written by a **real**
`create_deep_agent` (todos/files channels, `write_todos` and `ls` tool messages, plus a dangling
`ls` call added with `aupdate_state`) resumes under the new `create_agent` graph: answer returned,
both unanswered calls patched with `status="error"` ToolMessages.

## Must-fix

**M1. The SSE stream and `_active` stay open after `final` while LangSmith feedback is sent.**
`backend/app/routes/messages.py:355-359`: `final` is queued, then `await asyncio.to_thread(_auto_feedback, ...)`
makes two LangSmith HTTP calls; only then does `finally` (`:382-383`) pop `_active` and close the
stream. The frontend only finishes a turn when the stream closes (`frontend/lib/sse.ts:26-28`,
`ChatPanel.tsx:297`), so for the duration of those calls (unbounded by us; longer if LangSmith is
slow or down):
- the queued question does not send (it waits on LangSmith, not on the answer);
- the UI still shows Stop / "Ask next" and the stale status line with the pulse dot under the
  finished answer (`ChatPanel.tsx:474-480`; `status` is not cleared on `final`, `:256-270`);
- a Stop pressed in that window "cancels" the feedback call and nothing else.
There is no 409 window today *because* the stream closes after the pop; keep that ordering.
Fix: after `_save_answer` + `final`, pop `_active` and put `None` on the queue, then run the
feedback as a fire-and-forget task (add it to `_tasks`). Also `setStatus(null)` on `final`/`stopped`.
Add a test: with a slow `_auto_feedback`, the stream ends promptly after `final`.

**M2. Busy check and slot reservation are not atomic.** `messages.py:141` checks `_active`, then
`await session.commit()` at `:156`, and only `:164` sets `_active[chat_id]`. Two POSTs for one chat
(two tabs; a queued auto-send racing a manual send from another tab) both pass, run two agent
graphs on the same `thread_id` concurrently (interleaved checkpoint writes), and `_active` keeps
only the second task, so Stop cannot reach the first. Pre-existing gap, but M5's cancel now depends
on `_active` being exact. Fix: reserve the slot synchronously right after the check (e.g. a
`_reserved` set or a placeholder entry), release it on every early exit (429, exceptions before
`create_task`), and replace it with the task. Test: two concurrent POSTs -> one 200, one 409.

**M3. Cancel can double-save or lose the "Stopped." message.** `messages.py:353-370`.
- Cancel landing while `_save_answer` is committing (`:353`) can raise `CancelledError` after the
  row is committed but before `saved = True` (`:354`), so `:366` saves a second assistant message
  ("Stopped." after the real answer) and the client gets `stopped`, not `final`.
- A second cancel (another tab, or the idempotent API called twice) while `:366` is awaiting
  raises `CancelledError` inside the handler; `except Exception` (`:368`) does not catch it, so no
  "Stopped." is saved and no `stopped` event is sent (history: user message with no reply).
Fix: run both saves under `asyncio.shield(...)` (or set `saved = True` before the await and treat
the answer save as the commit point), and have `cancel_turn` skip `task.cancel()` once the turn is
past the agent phase (e.g. a per-turn `phase` flag). Test: cancel during a slow `_save_answer`
yields exactly one assistant row.

**M4. Required live check not done: long streamed answer vs `llm_timeout_s=12`.** The plan (M1
tests) asked for a live check; `latency-baseline.md` does not record one. By inspection of the
installed SDK: with httpx (aiohttp is not installed) `timeout` is per read, so a long stream is not
cut client-side. But `google/genai/_api_client.py:2063` also sends `X-Server-Timeout: 12`
(server-side deadline), and if `aiohttp` is ever installed transitively the SDK switches to
`aiohttp.ClientTimeout(total=12)` (`:2197`), which **would** cut every answer longer than 12 s.
Fix: run one live overview question (~1,000 output tokens, thinking low) and record the result in
`latency-baseline.md`; add a test that fails if `aiohttp` becomes importable, or pin the transport.

## Should-fix

S1. **No turn-level deadline.** Per-call worst case is 12 + 20 + 20 = 52 s per model step
(`build.py:36-47`, `config.py` llm_*_timeout_s), times 4-12 model calls per turn, so the "no turn
over 60 s" target is not enforced anywhere. Wrap the agent phase of `_run_turn` in
`asyncio.timeout(settings.chat_turn_deadline_s)` and save a short "Took too long" answer, the same
way Stop saves "Stopped.".

S2. **Summarization was dropped with deepagents; history grows without bound.** `create_agent`
(`build.py:46-54`) has no summarization or trimming. Every turn adds its `<source_text>` tool
results (several KB each) plus a `<kb_coverage>` prefix to the checkpoint, and every later model
call re-sends all of it. The prompt forbids reusing earlier citation ids (`prompts.py`
"never reuse ids from earlier turns"), so old tool results are dead weight that raises input tokens,
latency and free-tier TPM use as a chat gets longer. Add a `before_model` middleware that replaces
the content of ToolMessages from earlier turns with a one-line stub (or langchain's
`SummarizationMiddleware` with a token trigger). Measure with the probe on a 10-turn thread.

S3. **Breaker ordering can drop a model.** `breaker.py:152-156` calls `cooling_down()` twice per
model; if a cooldown expires between the two list comprehensions the model is in neither list,
and with one candidate left `assert last is not None` (`:185`) would fire. Compute once:
`flags = [(m, cooling_down(model_name(m))) for m in candidates]`.

S4. **Breaker string matching is broad.** `breaker.py:134-139` treats any error whose text contains
"503"/"429" as availability (e.g. a 400 message quoting a number). Prefer the status code /
exception class checks; keep text matching only for "resource_exhausted"/"unavailable".

S5. **Failover after tokens were streamed duplicates text in the draft.** If a model fails mid-stream,
the fallback's tokens append to the partial draft (`messages.py:237`, `ChatPanel.tsx:243`). Cosmetic
(the `final` answer replaces it), but emit a `status` ("Retrying with another model…") from
`CooldownFallbackMiddleware._failed` path or clear the draft on failover.

S6. **ChatPanel: Stop during the 1 s busy-retry window jams Stop.** In the window at
`ChatPanel.tsx:325-336`, `streamingRef` is true but nothing runs; Stop calls cancel -> 204,
`stoppingRef` stays true (`:356-367` only resets on error), so the retried turn shows "Stopping…"
disabled and cannot be stopped. Reset `stoppingRef` on a 204, or have Stop in that window simply
drop the queued retry.

S7. **ChatPanel: unmount mid-stream.** `postSSE` gets no `AbortSignal` (`ChatPanel.tsx:297`) and
the timers at `:326` and `:344` are not cleared, so after navigating away the queued question is
still auto-sent to the old chat in the background. Either abort and drop the queue on unmount
(useEffect cleanup), or decide that this is intended and say so in the spec. Also add
`key={chat.id}` on `<ChatPanel>` (`app/chat/[id]/page.tsx:200`) so per-chat state can never leak
across chats.

S8. **ChatPanel: a rejected queued send leaves a ghost bubble.** On a non-busy error from a queued
send, the text goes back into the input (`:315`) but the optimistic user bubble `localId` stays,
so the same text shows twice. Remove the bubble when the POST itself was rejected (status >= 400).

S9. **Cancel releases the embedder lock while torch is still running.** Cancelling a turn inside
`embed_query` (`embed.py:87-88`) releases the asyncio lock while the worker thread keeps encoding,
so the next caller runs a second torch call in parallel. Not a deadlock (no thread lock is held
across an await; `_load_lock` only guards load), just a broken "one torch call at a time" bound.
Acceptable; note it in the docstring or shield the `to_thread` call.

S10. **`latency_probe.py` no longer drives the agent like `_run_turn`.** It omits the
`<kb_coverage>` prefix (`scripts/latency_probe.py:121`) and percentiles exclude failed runs
(`summarize`), so p95 hides failures; time to first status is not recorded (plan M0). Reuse
`_turn_coverage` and report failure rate next to p95.

S11. **`coverage()` per turn does 5+ queries and builds capped item lists** just to produce counts
(`messages.py:261-276` -> `ingest/status.py`). Fine at today's sizes; add a counts-only variant if
the probe shows it above ~50 ms on the 1,725-document case.

## Answers to the brief's specific questions

- **`_active` cleanup / done-callback:** correct. `finally` pops before the task completes with no
  await in between; the done-callback only deletes if the entry is still this task. Two `None`
  sentinels are harmless (`_drain` stops at the first).
- **409 after `final`:** no window today (stream closes after the pop); M1's fix must keep "pop
  `_active`, then close the stream" in that order.
- **Breaker errors:** 503, 429, `TimeoutError`, any `*Timeout*` class (httpx `ReadTimeout`), and
  text matches. `CancelledError` and `GraphBubbleUp` correctly pass through. A 400/404 (bad model
  id) falls through to the fallback without cooldown, as intended.
- **record_cache:** single-flight correct; `shield` keeps one cancelled caller from cancelling the
  shared fetch; failures are not cached and propagate to all waiters; `force` skips the cache but
  joins an in-flight fetch (documented, reasonable). Callers get the cached object itself when
  `sign_archives=False` (`record_cache.py:73`); nobody mutates it today, but say so in the docstring.
  Note: the agent's `refresh_knowledge_base` starts a **forced** sync (`runner.start_background_sync`
  default `force=True`), so it always re-lists; only unforced syncs and `check_kb_status` share.
- **`<kb_coverage>` prefix:** not saved to `chat_messages` (`messages.py:153` stores the bare
  question), not shown to the user, not in the trace inputs, and has no effect on citation
  validation. It is persisted in the agent checkpoint every turn (see S2). Counts only, so no
  document text can carry instructions; a user can spoof it only in their own chat.
- **Embedder locks:** no deadlock path. FIFO `asyncio.Lock` lets a query in between batches
  (`test_query_gets_in_between_batches`).
- **Resume of deep-agent threads:** verified with a real deep-agent checkpoint (above). Not
  verified: whether Gemini accepts history containing calls to tools that are no longer declared
  (`write_todos`, `ls`, `task`). Check one old production thread live before shipping.

## Security

- Cancel endpoint (`messages.py:178-198`): owner-checked first (404 for others, same as the rest of
  the API), CSRF origin check applies via the app dependency, rate-limited 30/min per user,
  idempotent. The 5 s wait holds one request; acceptable. Approve, pending security-engineer's
  own review per the plan.
- Moving the 409 before the limiter (`:141-149`) means a busy-loop of POSTs is never rate-limited,
  but each costs only two indexed selects for an authenticated owner. Acceptable.
- Timing log (`:378-381`) and `timing.py` carry counts and model ids only. Good.

## Simplicity

- `deepagents` stays a runtime dependency (`pyproject.toml:26`) only for the probe's
  `--legacy-build`; move it to the dev group or drop the flag.
- Stale references: `TOOL_LABELS["task"]` (`messages.py:61`) and the comment at `:361-362` naming
  deepagents' middleware; point it at `app/agent/patch_tool_calls.py`.
- `breaker.py:76` imports a private langchain helper (`_sanitize_request_for_fallback`); fine while
  pinned, but add a test that exercises a fallback with a provider-specific setting so an upgrade
  that removes it fails loudly.
- `Embedder` Protocol has a method body for `warmup` (`embed.py:28-29`) that no implementation
  inherits; `main.py` uses `getattr` anyway. Declare it `...` or drop it from the Protocol.
