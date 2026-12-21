# 01 - UI audit: CRTC Proceeding Copilot (frontend/)

Author: designer-craft. Date: 2026-11-26. Source read: every file in `frontend/app`, `frontend/components`, `frontend/lib`.
Scope: presentation only. Everything in section A must survive the redesign unchanged in behaviour.

---

## A. Inventory: screens, components, states, requirements

### A0. Global (app/layout.tsx, app/globals.css)
- `<html lang="en">`, document title "CRTC Proceeding Copilot".
- Body: `min-h-screen bg-neutral-50 text-neutral-900 antialiased`. `globals.css` is only `@import "tailwindcss"`: no tokens, no font (falls back to Tailwind's system stack), no focus style.
- No shared shell: each page draws its own header/back link.
- Auth gate: `useRequireUser()` (lib) calls `/auth/me`; 401 redirects to `/login`. While loading, every protected page returns `null` (blank screen, no skeleton).

### A1. Login (`/login`)
- H1 "CRTC Proceeding Copilot".
- Google Identity button (`@react-oauth/google` `GoogleLogin`, rendered in a Google iframe; we can style the container, not the button internals beyond its documented props).
- On success POST `/auth/google` then `router.replace("/")`.
- Error state: `ApiError.message`, or "Login failed", or "Google sign-in failed", in red text below the button.
- Requirements to keep: the button, both error paths, the redirect.

### A2. Home / chat list (`/`)
- Header: "Your chats", user email, "Log out" (POST `/auth/logout` then `/login`).
- Primary action "New chat": POST `/chats` then push `/chat/{id}`. No pending state (double-click creates two chats; presentation can disable on press without changing behaviour? No - that is a behaviour change; flag only).
- Secondary link "Browse CRTC proceedings" -> `/cases`.
- List states: `null` -> "Loading…"; `[]` -> "No chats yet."; else rows: title + `updated_at` via `toLocaleString()`, each row links to `/chat/{id}`.
- No error state: if `/chats` fails the page stays on "Loading…" forever (behaviour gap, report only).

### A3. Chat page (`/chat/[id]`)
- Back link "← All chats".
- States: user loading -> null; 404 -> "Chat not found."; chat loading -> nothing rendered; loaded.
- Header: chat title (H1), "Thread id: {uuid}" (debug-level text exposed to end users).
- Case attachment:
  - Has `case_id`: card showing `notice_number` (mono) + case title (upstream text, plain text node only).
  - No `case_id`: link "Choose a CRTC proceeding for this chat" -> `/cases?chat={id}`.
- When case and case summary loaded: renders `KnowledgeBase` then `ChatPanel`. Without a case, no composer is shown (user cannot ask anything until a case is attached).
- `/cases/{id}` fetch failure is swallowed: KB and chat never appear, no message (report only).

### A4. ChatPanel (components/ChatPanel.tsx)
Data and behaviour (must not change):
- Loads history `GET /chats/{id}/messages`. If empty and not yet opened, auto-runs an "open" turn (`{open: true}`): the agent checks the KB and posts an opening message. A 409 on that open turn is silent.
- `runTurn` over SSE `POST /chats/{id}/messages`. Events handled:
  - `token` -> appends to `draft` (live streamed text).
  - `tool_start` -> clears draft, sets `status` to the tool's label.
  - `tool_end` -> clears progress.
  - `status` -> sets status label.
  - `progress` -> `{done,total,current}` when total>0.
  - `final` -> appends assistant message with `structured` answer + `run_id`.
  - `error` -> sets error.
  - `skip` -> ignored.
- Initial status label: "Checking knowledge base…" (open turn) or "Thinking…".
- Optimistic user bubble appended immediately on send.
- Connection error copy: ApiError message or "Connection lost. Reload to see the answer, if it finished."
- Auto-scroll to bottom (smooth) on messages/draft/status change.
- Send rules: trimmed, non-empty, not while streaming; input `maxLength=2000`; input disabled while streaming; Ask button disabled when streaming or empty.
- Presets (4 chips, send immediately): "Main themes in this case", "Industry positions (who argues what)", "Anything that relates to Rogers?", "What did the CRTC decide?". Always visible, disabled while streaming.
- Message rendering:
  - User: right-aligned black bubble, `whitespace-pre-wrap`.
  - Assistant with `structured`: paragraphs by `kind`: `heading` (h3), `body` (p), `note` (small italic grey). Text split on `[cN]` tokens; tokens matching a citation become a button labelled `N` with `title=doc_title`; unmatched tokens render as literal text.
  - Assistant without `structured`: plain `content`.
  - `citation_valid === false` -> amber alert "Some statements below could not be tied to a source passage. Verify before relying on them." (`role="alert"`).
  - `structured.warnings` and `n_citations` exist in the type but are not rendered today.
  - Feedback (only when `run_id`): "Was this helpful?" + two buttons using emoji 👍/👎 with aria-labels Helpful/Not helpful; once rated both disabled, selected one inverted. Fire-and-forget POST `/feedback`.
- Streaming block: dashed card, `aria-live="polite"`, status pill, `done/total · current`, draft text in grey.
- Error block: red, `role="alert"`.
- Loading history: "Loading…". History load failure: silently treated as loaded/empty (which then does NOT trigger open turn, since `.catch` sets loaded only).
- CitationPanel shown when a citation is selected; one at a time.

### A5. CitationPanel
- Fixed right overlay, full height, `max-w-md`, `role="complementary"`, `aria-label="Source"`. No backdrop, no focus trap, no Escape-to-close, focus not moved into it.
- Content: "Source [c3]" heading (shows the raw id with the `c` prefix, inconsistent with the pill which shows "3"); Close button.
- Doc title or "Untitled document"; Filer / Filed / Location (`¶ a` or `¶ a–b`, plus `· page n`), each falling back to "not recorded".
- Snippet blockquote, `whitespace-pre-wrap`.
- External link only if `safeHref` passes (https + crtc.gc.ca host): "Open document ↗", `target=_blank rel=noopener noreferrer`. Else "No public link available for this document."
- All fields are upstream text: plain text nodes only. Must stay that way.

### A6. KnowledgeBase (components/KnowledgeBase.tsx)
- Title "Documents for this case". Polls `/cases/{id}/sync-status` every 2 s while state in {queued, listing, ingesting}.
- Summary line (aria-live): "Loading…" | "Not synced yet." | "No documents on the public record." | "{N} documents on the public record · {E} searchable · {B} need your upload · {S} skipped · {F} failed · {P} pending" (zero parts omitted).
- "Last checked {date}" when `last_synced_at`.
- Button "Sync documents" / "Working…" (disabled while starting/running/uploading). POST `/cases/{id}/sync`. 429 -> "You have started several syncs recently. Please wait a few minutes."
- Progress line (aria-live) while running: "Reading documents: d of t · current" | "Checking the public record…" | "Waiting to start…".
- Error banners: state `error` -> "The last sync failed (…). Documents already read are unaffected."; `listing_failed` -> "The CRTC public record could not be listed, so this may be out of date."; `last_result.warnings[]` as amber lines; local `error` red text.
- Record states: `not_synced`, `empty` (neutral explanatory note "…That is normal, not an error…"), `partial` (amber "This knowledge base is incomplete…" with counts), `complete` (green "Every document on the public record is searchable.").
- Four `<details>` lists: Searchable (closed), Blocked by the site (open), Failed (open), Skipped (closed). Each item: title (safe link or text), filer, reason text from a 18-entry `REASONS` map keyed by `reason_code`, plus raw reason in grey, or `note`. "…and N more not shown." when truncated.
- Upload panel (shown if blocked+failed>0 or skipped>0): explainer copy, step 1 link "Open the proceeding on the CRTC site" (safe href only), step 2 file input label "Upload ZIP or files" / "Uploading…", accept `.zip,.pdf,.docx,.html,.htm`, one file, input reset after pick, disabled while busy. 429 copy for uploads.
- Upload result: "Upload read: e of f files added (m matched…, a added as new)." + up to 5 rejected names with reasons. `upload_failed` -> red "The upload could not be read: …".
- The whole panel is always expanded inline above the conversation.

### A7. Cases browser (`/cases`)
- URL is the single source of truth; keys: q, status, sector, proceeding_type, year, applicant, province, closing_within, deadline_from, deadline_to, has_documents, sort, page, page_size; plus `chat` (attach target, not sent to API). Must stay shareable/bookmarkable.
- Back link "← Back to chat" (if `chat`) or "← All chats". H1 "CRTC proceedings". Sub-copy varies by `chat`.
- Search form (`role="search"`): q (debounced 250 ms, maxLength 200, placeholder "e.g. 2026-259 or Rogers").
- Filters grid: Status (open default/closed/all, with counts), Sector (any/telecom/broadcasting/compliance with counts), Proceeding type (facet list + keep-selected-when-zero), Year posted (same), Applicant (debounced text, datalist type-ahead from `/cases/applicants` after 2 chars), Province (licence renewals only), Deadline from/to (native date inputs).
- Toggle chips "Next 7 days" / "Next 30 days" (aria-pressed, counts, mutually exclusive by value), checkbox "Has documents (n)", "Clear all filters" (disabled when nothing active; preserves `chat`).
- Result meta (role=status, aria-live): "{matched} matching of {total} proceedings" or "Loading…", plus " · list may be out of date (refresh failed)" when `stale`.
- Sort select (6 options; "Best match" only when q present), Per page 25/50/100.
- Errors (role=alert): "Could not load cases: …"; select errors incl. 409 "This chat already has a case. Start a new chat to pick a different one."
- No-results: "No proceedings match these filters." + hint + Clear button when filters active.
- Table (min-width 56rem, horizontal scroll; sr-only caption): Notice (mono, external safe link if https), Subject (line-clamp-3 + meta "type · sector · N documents"), Status, Posted, Deadline, Applicant, action "Select"/"Selecting…" (all disabled while one is selecting; aria-label "Select proceeding {n}").
- Loading over existing data: table fades to 60% opacity with `aria-busy`. First load: table header with empty body (no skeleton).
- Pagination: Previous / "Page x of y" / Next, only when pages>1.
- Select flow: create chat if no `chat` param, PATCH case_id, push to chat.

### A8. lib (read-only, must not change)
`api.ts` (fetch with cookie, ApiError), `sse.ts` (POST SSE parser), `safe-url.ts` (crtc.gc.ca https only), `use-user.ts` (auth gate).

---

## B. What looks unpolished, and why

1. **No identity.** Default system font, neutral-50 page, black buttons. Nothing says Rogers or "internal tool you can trust". The H1 on login is the only branding.
2. **No app shell.** Every page is a centred column with an underlined text back link. Moving between chats means going back to the list. ChatGPT/Notion users expect a persistent left rail with chats and "New chat".
3. **Underlined text used as buttons** ("Log out", "Clear all filters" is a bordered button *and* underlined). Mixed affordances read as unfinished.
4. **Emoji feedback icons** (👍/👎) render differently per OS and look casual in a regulatory tool.
5. **Blue citation pills** and blue upload panel introduce a second accent with no system reason; amber, green, red and blue boxes all use the same bordered-rectangle treatment, so the KB panel looks like a stack of alerts ("box soup").
6. **Debug leakage:** "Thread id: {uuid}" under the chat title.
7. **Hierarchy collapse in chat:** case card, KB panel, messages and composer all share `rounded border bg-white`; the KB panel (often long, with four expanded lists) pushes the conversation below the fold, so the core task (ask, read answer) is not the visual focus.
8. **Composer** is a single-line input with a separate "Ask" button, below the presets, not anchored to the viewport bottom. Long questions are cramped; nothing tells you Enter sends.
9. **Streaming state** is a dashed box with a grey pill; the draft text is grey and reads as disabled. There is no sense of progress continuity from status to answer.
10. **Citation panel** has no backdrop on mobile, no Escape, no focus management, inconsistent label ("[c3]" vs "3"), and a solid black CTA with a text arrow glyph.
11. **Loading states** are the word "Loading…" or a blank page. No skeletons; layout jumps when data arrives.
12. **Cases page** is a long form block of 8 equal-weight controls before any results; filters and results compete. Table header is uppercase grey (default-ish), Select buttons are black and repeat on every row, creating a column of heavy blobs. Status is plain capitalised text with no visual coding; deadlines are raw ISO dates with no urgency cue.
13. **Inconsistent radii and sizes:** `rounded` (4 px) everywhere except `rounded-full` chips; buttons vary between `py-0.5`, `py-1`, `py-1.5`, `py-2`.
14. **No focus-visible styling** beyond browser defaults; several icon-less buttons rely on colour inversion only for state.
15. **Dates** use `toLocaleString()` (seconds included, locale-dependent) in the chat list and KB; noisy.
16. **Error copy is good** (specific, honest). Keep the wording; just give it a consistent component.

## C. Behaviour gaps noticed (report only; not in a presentation-only scope)
- Home list never leaves "Loading…" if `/chats` fails.
- Chat page shows nothing if `/cases/{case_id}` fails.
- "New chat" has no in-flight guard (double click = two chats).
- `structured.warnings` is never shown to the user.
- Citation drawer lacks Escape/focus trap. Adding keyboard handling is arguably behaviour; flagged in 03-plan as "presentation-layer a11y" for founder approval.
