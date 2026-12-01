# Plan: cut chat latency + let users type at any time

## Context
Chat turns take 20–110 s. In the LangSmith traces, about 80% of that time is Gemini:
- `gemini-3.5-flash` returns 503/429 errors and has 80–100 s stalls on ~4k-token calls.
- `build.py` sets no timeout and `max_retries=2`, and those retries run hidden inside the SDK.
- `ModelFallbackMiddleware` tries the overloaded main model first on every call.

The rest of the delay is our own work:
- **The automatic opening turn.** It calls `check_kb_status`, which fetches the CRTC list live. That fetch waits in the 5 s politeness queue behind auto-sync, which is fetching the same list.
- **`refresh_knowledge_base`** blocks a turn for up to 45 s.
- **The embedder lock.** A search query waits behind sync's embedding of a whole document.
- **The deepagents prompt and extra round trips.**

The input box is locked because of `disabled={streaming}` ([ChatPanel.tsx:387](frontend/components/ChatPanel.tsx#L387), and :392 for the button). A new chat auto-runs the opening turn, so the box is locked from the start. The backend also returns 409 while a turn runs.

The team's input is from tech-lead, ai-engineer and designer-craft (reports in this session).

**Founder decisions (2026-11-30)**
- Remove the opening turn.
- Queue messages typed during an answer, plus a real Stop.
- Choose the main model by benchmark.

Record these as `docs/decisions/005-chat-latency.md` and update `docs/team/STATE.md`.

**Hard rules kept**
- Do not lower the 5 s CRTC interval.
- All CRTC fetching goes through `app/crtc/client.py`.
- Decision 004 UI unchanged.

## Targets (question turns)
| Measure | p50 | p95 |
|---|---|---|
| First status event | < 0.3 s | < 0.5 s |
| First answer token | ≤ 6 s | ≤ 15 s |
| Total | ≤ 15 s | ≤ 35 s |

No turn should run longer than 60 s.

## Milestones (in order; each one ships on its own)

### M0: Baseline harness (ai-engineer)
- `backend/scripts/latency_probe.py`
  - Runs about 10 real questions on cases 202605535, 202605809 and one more.
  - Includes a Rogers question, "what did the CRTC decide", an overview question and one question the case can't answer.
  - Calls the agent the way `routes/messages.py` `_run_turn` does, 5 runs each.
  - Records time to first status, time to first token, total time, number of LLM calls, tokens, the model that served each call, and `citation_valid` (from `app/agent/citations.py`).
  - Prints p50/p95.
- `backend/scripts/langsmith_latency.py`: reads recent `crtc_chat_turn` traces, based on the scratchpad `lat.py`/`lat2.py` used for this diagnosis.
- One structured timing log line per turn in `messages.py`.
- Done when it saves a baseline in `docs/engineering/latency-baseline.md`.

### M1: Model calls fail over fast (ai-engineer)
- `app/agent/build.py:19-29`:
  - Pass `timeout=settings.llm_timeout_s` (default 12 for the main model, 20 for fallbacks) and `max_retries=1`. In langchain-google-genai 4.5.3, `max_retries=1` means no retry.
  - Add `thinking_level=settings.llm_thinking_level` (default `"low"`).
  - Add `max_output_tokens` of about 1200.
- New `app/agent/breaker.py`: subclass or wrap `ModelFallbackMiddleware`.
  - A module-level `{model: cooldown_until}`.
  - A 503, 429 or timeout puts that model on a 180 s cooldown (`llm_breaker_s`), and the next healthy model goes first.
- `app/config.py` and `.env.example`: add the new settings.
- Prompt: "keep answers under ~350 words unless an overview is asked for".
- Tests with fake models:
  - a 503 reaches the fallback in under 100 ms
  - the next call skips the main model during the cooldown
  - a hung model gives up at the timeout
  - a long streamed answer isn't cut off by the timeout (check live)
- Then run M0 for 3.5-flash, 3-flash-preview and 3.1-flash-lite at thinking low and medium. Set `LLM_MODEL` to the fastest model whose `citation_valid` stays at 100% and whose answers keep the expected facts. Record it in decision 005.

### M2: No CRTC traffic and no blocking inside a question (backend-engineer)
- **Remove the opening turn.**
  - Frontend: drop the `runTurn({open:true})` auto-call in `ChatPanel.tsx:264-266`. An empty chat shows the existing preset question chips instead.
  - Backend: keep `open` accepted in the API, so old clients still work, but it no longer runs automatically.
  - Remove the "FIRST call check_kb_status" rule from `prompts.py:15-17`.
- **Coverage from the database.** Add a coverage summary to `CaseContext` (`app/agent/context.py`), read from the DB once per turn and injected as a short system line. This keeps "never answer silently from a partial knowledge base".
- **`refresh_knowledge_base`** (`kb_sync.py`): start the background sync and return `in_progress` straight away, with no 45 s wait.
- **`check_kb_status`**: used only when the user asks. It reads the CRTC list through one cached request per case shared with sync, kept 300 s (`app/ingest/check.py`). Concurrent callers share that one request, so we send fewer requests and keep the 5 s interval.
- Tests:
  - a question turn makes 0 CRTC requests (counting fake client)
  - refresh returns in under 1 s
  - check and sync running at the same time make one list request

### M3: Embedder doesn't block search (backend-engineer)
- `app/ingest/embed.py`: hold the lock once per batch (`kb_embed_batch_size`), not once per document, so a query can get in between batches.
- Load the model at app startup (`app/main.py` lifespan).
- Test: with a slow fake model, a query finishes in under 0.5 s while a 50-batch embed is running. M0 live check: search p95 ≤ 1.5 s during a sync.

### M4: Leaner agent (ai-engineer)
- Replace `create_deep_agent` with `langchain.agents.create_agent` in `build.py`, keeping:
  - the 4 tools
  - the breaker or fallback middleware
  - the checkpointer and `context_schema`
  - the middleware that repairs dangling tool calls
- Check that `_stream_agent` still filters on `langgraph_node == "model"` (`messages.py` ~L194).
- Remove the "do not use file or shell tools" line from the prompt.
- Prompt: "issue independent searches in one step".
- Optional, only if M0 shows it helps: run the first `hybrid_search` on the user's question in code and inject its `<source_text>` blocks, so most questions take one LLM call.
- Done when:
  - existing tests pass
  - first-call input tokens are below the M0 figure
  - a question takes ≤ 3 LLM calls
  - `citation_valid` is unchanged

### M5: Type at any time + real Stop (frontend-engineer + backend-engineer)
**Backend:** add `POST /chats/{id}/turn/cancel`.
- Owner-checked, rate-limited and idempotent.
- It cancels the running task in `_active` (`messages.py:47`).
- On cancel, `_run_turn` saves an assistant message "Stopped." so the conversation history stays valid (no dangling tool call), and emits SSE `final`/`stopped`.
- Move the `chat_limiter.hit` call after the 409 check, so a rejected 409 doesn't use up a rate-limit slot.
- Tests:
  - cancelling mid-tool-call, then a new turn succeeds
  - another user can't cancel your turn
  - cancelling when no turn is running returns 204

**Frontend:** `ChatPanel.tsx`, following the designer's spec.
- The input is never disabled.
- While answering, the button reads **Ask next** (secondary) and the placeholder is "Ask a follow-up. It sends when this answer finishes." The line under the input reads "…Enter to queue."
- **Queue of one:**
  - The queued message shows as a bubble with a border (`border-line bg-canvas text-ink-2`) and the caption "Sends when this answer finishes · Edit · Remove".
  - It sends automatically within 500 ms of `final`, retrying once after 1 s on 409/429.
  - If the running answer fails, the queued message isn't sent automatically: "Not sent because the previous answer failed. Send now · Edit · Remove".
- **Stop:** a secondary **Stop** button, shown only while answering. It moves to **Stopping…** until the cancel is confirmed.
- Esc does not stop.
- Focus stays in the input.
- An `sr-only` polite live region announces "Question queued…", "Sending your queued question", "Answer stopped", and so on.
- Preset chips go through the same queue.
- Update `docs/design/spec.md` (composer states section). designer-craft reviews the built UI.

## Reviews (per skill)
- tech-lead reviews each milestone's diff.
- security-engineer reviews M5's cancel endpoint (authorization, abuse).
- designer-craft reviews M5's UI.

## Verification
- `cd backend && uv run pytest` passes; the baseline is 681 passed. Ruff stays at 63.
- `cd frontend && npm run typecheck && npm run build` are clean.
- Run `uv run python scripts/latency_probe.py` before M1 and after each milestone, and compare with the targets table. Add the results to `docs/engineering/latency-baseline.md`.
- Manual checks in the browser:
  - A new chat opens with the box ready immediately.
  - Typing during an answer queues the message, and it sends afterwards.
  - Stop ends the answer, and the next question works.
  - With `LLM_MODEL` set to an invalid model name, the fallback answers within about 15 s.
- LangSmith: `scripts/langsmith_latency.py` shows no turn over 60 s after the change.

## Risks
- **The 429s may come from Gemini free-tier quota.** No code fix covers that; a paid tier would be the founder's call.
- **Fallback models may cite less reliably.** The M0 quality gate guards against this.
- **The cached CRTC list can be up to 5 minutes old.**
- **`_active` and cancel assume a single backend worker.** That is true today; the risk is noted in decision 005.
