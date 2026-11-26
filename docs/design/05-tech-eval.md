# 05 Technical evaluation of 03-plan-v2.md (main session)
Date: 2026-11-26. Method: read v2 spec against frontend source (ChatPanel, CitationPanel, pages, lib) and the 01-audit inventory.

## Verdict
Buildable without changing behaviour, provided the guardrails below are followed. No requirement from the audit is dropped; every moved/renamed item is listed in v2 section 13.

## Functionality preserved (checked)
- lib/api.ts, sse.ts, safe-url.ts, use-user.ts untouched. ChatPanel exported props (chatId, onTurnDone), CitationPanel props, KnowledgeBase props (caseId, sourceUrl) unchanged. runTurn, SSE event handling, send rules, 2000-char cap, disabled-while-streaming, feedback logic unchanged; only classNames, markup wrappers and internal (non-exported) helper props change.
- Citation safety: safeHref gate and rel=noopener kept; upstream text stays React text nodes.
- KnowledgeBase polling survives because the context aside is hidden with display:none, never unmounted. Portal target (#kb-status-slot) must exist before badge renders; spec handles with mount effect.
- Only new network call: sidebar GET /chats after user is loaded (existing endpoint, read-only).
- Log out / New chat move into the rail with same visible text and the same calls.

## Risks and guardrails for the engineer
1. next/font/google fetches fonts at build time; if the build environment is offline it fails. Fallback: keep the CSS variables and system font stack, report it, do not add dependencies.
2. `--color-*: initial` in @theme (v2 2.2 last step): do it last, only if `next build` passes; otherwise leave Tailwind defaults and remove stale neutral/blue/red classes.
3. position:fixed panels must have no transformed/filtered ancestors (v2 3.2).
4. Logo file not supplied: BrandLogo falls back to text. Do not draw a pinwheel.
5. Dates: use local date-only parsing (v2 4) to avoid UTC off-by-one.
6. No new dependencies. No edits outside frontend/app, frontend/components, frontend/public. Never touch backend/ or frontend/lib.
7. Anything in the spec that would require a behaviour/prop/API change: do not do it, list it in the report.

## Not accepted from critique (recorded by designer)
Upload step labels already contain "1."/"2." in code; drawer auto-close would need a new prop. Both agreed out of scope.

## Open for founder on return
Logo file path; serif choice (Source Serif 4 for answers); "Answer" label; horizontal-scroll cases table on mobile; sidebar recent chats.
