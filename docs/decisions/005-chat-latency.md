# 005: Chat latency and typing at any time

Date: 2026-11-30. Decided by the founder. Plan: `docs/engineering/latency-plan.md`.

Context: chat turns took 20-110 s. LangSmith traces show ~80% is Gemini (503/429, 80-100 s stalls,
SDK-internal retries, no timeout, fallback always retries the overloaded primary). The rest: the
automatic opening turn (live CRTC fetch queued behind auto-sync), a 45 s blocking refresh tool, the
embedder lock, deepagents prompt overhead. The input box is disabled while a turn streams and a new
chat starts with the opening turn, so users cannot type.

Choices:
- Remove the automatic opening turn; coverage is shown by the scope row (decision 004).
- Input never disabled; one message typed during an answer is queued and sent after it; a real Stop
  backed by a cancel endpoint (no client-only fake stop).
- Primary model chosen by a latency + citation-quality benchmark (M0), not by hunch. Until then:
  per-call timeouts, no SDK retries, and a cooldown breaker so a failing model is skipped.
- Swap create_deep_agent for langchain create_agent (no filesystem/subagent tools used).

Kept: 5 s CRTC politeness interval; all CRTC fetching via app/crtc/client.py; decision 004 UI.
Known limit: in-memory `_active` and cancel assume a single backend worker.
Targets (question turns): first token p50 <=6 s / p95 <=15 s; total p50 <=15 s / p95 <=35 s; none >60 s.
