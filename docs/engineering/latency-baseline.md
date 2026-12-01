# Chat latency baseline and model benchmark (M0, M1)

Measured 2026-11-30 with `backend/scripts/latency_probe.py` (drives the agent like `_run_turn`,
no HTTP). 10 questions over 3 cases, 2 runs each. Raw JSON (with answers) is in
`backend/scripts/out/` (git-ignored). `backend/scripts/langsmith_latency.py` summarises the same
numbers from LangSmith traces.

Cases: 202605535 (98 chunks), 2026-210 device unlocking (1519 chunks), 202605809 (1725 documents
in the DB but 0 chunks, i.e. nothing embedded).

## Baseline: the agent as it was before M1

Config: `gemini-3.5-flash`, fallbacks `gemini-3-flash-preview,gemini-3.1-flash-lite`, SDK
`max_retries=2`, no timeout, `ModelFallbackMiddleware` (probe flag `--legacy-build`).

| Measure | p50 | p95 | Target p50 / p95 |
|---|---|---|---|
| First token | 27.3 s | 59.3 s | 6 / 15 |
| Total | 39.2 s | 94.5 s | 15 / 35 |

20 runs: 1 failed outright (503 on all models), 19 answered. Mean 11.9 LLM calls per turn
(2.9 tool calls), of which 148 failed calls with `GoogleRateLimitError` (429) and 2 with 503.

| Question | first token p50 / p95 (s) | total p50 / p95 (s) | LLM calls | cite ok |
|---|---|---|---|---|
| m59-themes | 27.3 / 55.4 | 36.2 / 94.5 | 15.0 | 100% |
| m59-decision | 18.5 / 18.5 | 18.7 / 18.7 | 8.0 | 100% |
| m59-rogers | 21.7 / 41.0 | 48.4 / 48.5 | 14.5 | 100% |
| m59-parties | 49.9 / 54.3 | 50.2 / 54.8 | 9.0 | 100% |
| m59-nope (unanswerable) | 21.4 / 22.2 | 29.6 / 32.1 | 15.0 | 100% |
| unlock-decision | 28.9 / 59.3 | 39.6 / 60.1 | 10.5 | 100% |
| unlock-rogers | 30.1 / 37.8 | 38.5 / 39.2 | 13.5 | 100% |
| unlock-themes | 21.3 / 41.3 | 28.4 / 42.5 | 9.0 | 100% |
| unlock-dates | 21.3 / 24.6 | 21.9 / 25.0 | 9.0 | 100% |
| c450-decision | 20.2 / 26.9 | 29.8 / 47.9 | 13.5 | 0% (see note) |

Who served the successful LLM calls: `gemini-3.1-flash-lite` 65, `gemini-3-flash-preview` 17,
`gemini-3.5-flash` (reported by the API as `gemini-3.6-flash`) 2. The primary model almost never
answered.

Root cause found: the Gemini key is on the **free tier**, and the 429 body says
`generate_content_free_tier_requests, limit: 20 ... per day` per model (checked for
`gemini-3.5-flash` and `gemini-3-flash-preview`; retry in about 12 h). One chat turn makes about 4-12
model calls, so a handful of turns exhausts a model for the day. No code change fixes this; it needs a
paid tier or a different key. This also explains why the earlier traces showed "stalls": the SDK
retried 429s and 503s internally.

Note c450-decision: that case has 1725 documents but no chunks, so the agent correctly has nothing to
cite (`cite ok` 0% is expected). It also answered "This proceeding has no documents on the public
record yet" which is wrong for a case with 1725 documents in the DB (belongs to the coverage work,
not latency).

## M1 benchmark: models alone, thinking low (`--fallbacks ""`)

Run right after the baseline, the same day.

| Model | Result |
|---|---|
| gemini-3.5-flash | 20/20 runs failed in about 0.1 s: 429, free-tier daily quota (20/day) used up. No latency data. |
| gemini-3-flash-preview | 20/20 runs failed in about 0.1 s: same 429. No latency data. |
| gemini-3.1-flash-lite | 6 of 20 answered; 14 failed (10 `ReadTimeout` at the 12 s limit, 4 x 503). |

gemini-3.1-flash-lite, answered runs only (n=6, so indicative only):
first token p50 13.3 s / p95 32.2 s, total p50 20.5 s / p95 37.4 s, 4.0 LLM calls on average,
citation_valid 83%, about 112 words.

Medium thinking was not run: no model had quota or capacity left.

## M1 failover check: current defaults (3.5-flash, then 3-flash-preview, then 3.1-flash-lite)

6 runs, 3 questions. A turn where every model fails now gives up in 2.8-15.7 s (before: 46-60 s).
When the 429 models are on cooldown a call goes straight to 3.1-flash-lite (log lines
`model ... on cooldown`). 1 of 6 runs answered fully (unlock-dates, first token 14.4 s, total 18.8 s);
5 failed because 3.1-flash-lite itself returned 503 or timed out at that moment.

## Recommendation for `LLM_MODEL`

Not decidable from this data. 3.5-flash and 3-flash-preview could not be measured (daily free-tier
quota used up, resets in about 12 h), and 3.1-flash-lite alone is flaky right now (503, 12 s
timeouts) although it is the only model that answered. Re-run after the quota resets, or after
enabling billing:

```
cd backend
for m in gemini-3.5-flash gemini-3-flash-preview gemini-3.1-flash-lite; do
  uv run python scripts/latency_probe.py --runs 3 --model $m --thinking-level low --fallbacks ""
done
```

Pick the fastest with citation_valid 100% and answers that keep the expected facts (compare the
`answer` fields in the JSON). Until then keep `LLM_MODEL=gemini-3.5-flash` with the two fallbacks:
the breaker now makes the exhausted models cost about 0.1 s per call instead of the full retry chain.

## M4: create_agent instead of create_deep_agent (offline measurement, 2026-11-30)

No live probe run (free-tier quota is exhausted; not burned). Measured offline with a fake model
that records what the first model call receives (same system prompt, same 4 app tools):

| | deep agent (before) | create_agent (after) |
|---|---|---|
| tools sent to the model | 12 (4 app + ls, read_file, write_file, edit_file, glob, grep, delete, task) | 4 |
| tool-schema JSON | 12,726 chars | 2,227 chars |
| system prompt | 3,917 chars | 3,917 chars (+1 sentence, -1 sentence) |
| approx. first-call input | about 4,160 tokens (chars/4) | about 1,540 tokens (chars/4) |

About 63% fewer first-call input tokens, repeated on every LLM call of a turn. Caveat: with the
fake model deepagents added no text to the system prompt; with a real model it may append more, so
the real saving is at least this. Chars/4 is an estimate, not Gemini's tokenizer.
Not yet measured: LLM calls per question and citation_valid (need a live run after the quota resets:
`uv run python scripts/latency_probe.py --runs 3`).
