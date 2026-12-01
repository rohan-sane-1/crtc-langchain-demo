# Build spec: chat coverage and "Get the missing documents" cleanup

Author: designer-editorial. Date: 2026-11-30. Binding: decision 004. Base: `round2-editorial.md`, plus the agreed pieces
from craft and delight (full-panel drop overlay, "+N" after an add, confirmation line after Open, current-step emphasis).
Presentation only, using existing tokens and primitives. This spec replaces `kb-sync-spec.md` for the chat page.

## 0. Definitions (one function, every surface reads it)
New `frontend/lib/coverage-state.ts` exports `coverageState(sync)`. ScopeRow, CoverageButton and the panel read only this,
so they cannot disagree. Add `pending_docs: DocItem[]` and `incomplete_count: number` to `Coverage` in `lib/api.ts`. The API
already returns both, so there is **no backend change**.
- `benign` = sum of `reasons.skipped[code]` where code starts with `duplicate_format` or `os_junk` (mirrors backend `BENIGN_SKIP_PREFIXES`).
- `record = total_docs_on_record - benign` is the denominator everywhere. This keeps a complete case reading "all 240"
  instead of "240 of 245".
- `searchable = embedded`; `download = counts.blocked`; `unreadable = counts.failed`; `waiting = counts.pending`;
  `unsupported = counts.skipped - benign`. Invariant: `record - searchable = download + unreadable + waiting + unsupported`.
- `fixable = download + unreadable > 0`. `firstSync = running && !last_synced_at`. `adding = sync.uploading`.
- Kinds, first match wins: `loading` > `ensureError` (ensure error or statusError, not running) > `syncFailed` >
  `listingFailed` > `firstListing` / `firstIngesting` (firstSync, or never + ensure pending) > `never` > `empty` > `complete`
  > `download` (download > 0) > `unreadable` (unreadable > 0) > `waiting` > `unsupported` > `scannedPages`
  (partial, all four counts 0, `incomplete_count > 0`).
- `deferred` (ensure returned `state: "deferred"`) is not a kind. It changes only the panel meta line (section 4.4).

## 1. Component map
| File | Fate |
|---|---|
| `components/SyncStatus.tsx` (CoverageBanner, SyncBadge) | **Delete.** No sticky strip under the header, no badge. |
| `components/MissingDocs.tsx` (tinted card, dashed drop zone, ZIP list, interventions link) | **Delete.** |
| `components/KnowledgeBase.tsx` (summary line, Alerts, open lists) | **Delete.** Replaced by `Coverage.tsx`. |
| `components/ScopeRow.tsx` | **New.** First row of the composer's sticky block (section 2). |
| `components/CoverageButton.tsx` | **New.** Header state button. Replaces SyncBadge and the below-xl "Documents" button. |
| `components/DocumentsPanel.tsx` | **New.** The aside: section order, drag handling, overlay. Moved out of `page.tsx`. |
| `components/GetMissingDocs.tsx` | **New.** Intro + Step 1 + Step 2 + add result. |
| `components/Coverage.tsx` | **New.** Figure, reason rows, Searchable documents, meta line. |
| `components/DropOverlay.tsx` | **New.** Full-panel overlay while files are dragged. |
| `components/ChatPanel.tsx` | **Edit.** New `scope?: ReactNode` prop rendered first in the sticky block; listens for `kb:show-documents` and runs `setCitation(null)`; opening-turn change (section 2.5); trust line. |
| `app/chat/[id]/page.tsx` | **Edit.** Uses DocumentsPanel, CoverageButton, ScopeRow. `showDocuments()` replaces `getMissing()`. |
| `lib/use-case-sync.ts` | **Edit.** Record `embedded` when an add starts. `uploadSummary.delta = embedded after final refresh - before`. Strings use "add", not "upload". |
| `components/ui/icons.tsx` | **Edit.** Add `CheckIcon` (`<path d="m5 12 5 5 9-10" />`). |
| `lib/reasons.ts`, `ui/*`, `CitationPanel.tsx`, `AppShell.tsx` | Unchanged. |
`related_zip_links` and `documents_page_url` stay in the API but nothing renders them. The interventions link and the
ZIP buttons leave the UI entirely, including the closed lists.

## 2. The scope row
**Placement.** First child of the sticky block in `ChatPanel` (the `div.sticky.bottom-0` at line 359), above the presets.
It is never dismissed and never collapses, and it renders for every chat that has a case.
**Layout.** `<div class="mb-3 flex flex-wrap items-baseline gap-x-3 gap-y-1 border-l-2 py-0.5 pl-3 {rule}">`.
Sentence `<p class="text-meta text-ink">`, figure `<strong class="font-semibold tabular-nums">`. Action is a `<button>`
styled `inline-flex min-h-6 items-center text-meta font-semibold text-ink underline decoration-line-strong
underline-offset-2 hover:decoration-ink`. No icon, fill or dot. When syncing, a `Spinner` sits after the sentence
(`ml-1 align-[-2px]`, aria-hidden).
**Rule tokens.** `border-warning` (she can fix it) · `border-danger` (our failure) · `border-line` (complete, syncing,
waiting, empty, never). Text in brackets is hidden below sm (`max-sm:hidden`), so the short version stays a sentence.

| Kind | Rule | Sentence (bold = figure) | Action |
|---|---|---|---|
| loading | line | `Skeleton h-4 w-72` | none |
| firstListing | line + Spinner | Syncing this case's public record. [You can ask now.] | none |
| firstIngesting | line + Spinner | Syncing: **34 of 120** documents so far. [You can ask now.] | none |
| never | line | Copilot hasn't synced this case yet, [so answers have nothing to cite]. | Sync now |
| empty | line | Nothing has been filed on this case's public record yet. | none |
| complete | line | Answers can see all **240** documents [on this case's public record]. | none |
| download | warning | Answers can see **12 of 1,558** documents [on this case's public record]. | Get the missing documents |
| unreadable | danger | Answers can see **114 of 120** documents. [Copilot couldn't read the rest.] | Sync again |
| waiting (not running) | line | Answers can see **80 of 120** documents. [The rest are waiting to sync.] | none |
| unsupported | line | Answers can see **114 of 120** documents. [The rest are file types Copilot doesn't support.] | none |
| scannedPages | line | Answers can see all **120** documents, [but some scanned pages couldn't be read]. | none |
| syncFailed | danger | The last sync failed, so new filings may be missing. Answers can see **12 of 1,558**. | Try again |
| listingFailed | danger | Copilot couldn't get this case's list from the CRTC site, [so new filings may be missing]. Answers can see **12 of 1,558**. | Try again |
| ensureError, coverage known | danger | Copilot couldn't look for new filings, [so some may be missing]. Answers can see **12 of 1,558**. | Try again |
| ensureError, no coverage | danger | Copilot couldn't load this case's documents. [Answers may have nothing to cite.] | Try again |

- **Re-sync over known coverage** (running, not firstSync) or **adding**: the sentence and figure of the underlying kind
  stay, and the Spinner is appended. "Sync again" / "Try again" / "Sync now" are hidden while running or adding. "Get the
  missing documents" stays.
- In a failure kind, `download > 0` keeps the danger rule and "Try again". The panel still leads with the steps.
- Actions: "Get the missing documents" calls `showDocuments({ focus: "get" })`. "Sync again" and "Sync now" call
  `sync.start()`. "Try again" calls `sync.start()` for syncFailed and listingFailed, and `sync.retryEnsure()` for ensureError.
  If `sync.error` is set, a second line `w-full text-meta text-danger` (role=alert) reads "Couldn't start a sync. {message}".
  The 429 message becomes "You've synced or added files several times recently. Wait a few minutes, then try again."

### 2.1 `showDocuments({ focus })` (page.tsx; also used by CoverageButton with `focus: "top"`)
1. `window.dispatchEvent(new Event("kb:show-documents"))`, so ChatPanel closes any open source.
2. **xl (`min-width: 80rem`):** scroll the aside to `top: 0` (smooth, or `auto` under reduced motion). After two
   `requestAnimationFrame`s (so CitationPanel's focus-restore runs first), focus the target heading with `preventScroll`.
   Target: `#get-missing-docs` if rendered, otherwise `#coverage-heading`. There is no flash ring; the focus outline is the cue.
3. **Below xl:** record `returnTo = e.currentTarget` and open the drawer. When it opens, focus the same target heading,
   not Close. Escape or Close returns focus to `returnTo`.

### 2.2 Opening chat turn (decision: stops showing sync progress). Frontend-only.
`backend/app/routes/messages.py` needs no change. The sync progress comes from three things: ChatPanel's initial
`setStatus("Checking knowledge base…")` for `open` turns (ChatPanel.tsx:182), the `tool_start` labels for
`check_kb_status` and `refresh_knowledge_base` (`TOOL_LABELS`, messages.py:50-56), and the `progress` events from
`poll_progress` (messages.py:176-181, started at :212-213). In `runTurn`, when `body.open`:
- the initial status is "Thinking…";
- `tool_start` with `name` `check_kb_status` or `refresh_knowledge_base` keeps "Thinking…" (other tools keep their labels);
- `progress` events are ignored, so no bar and no "34/120".
The backend keeps emitting them, which costs nothing. For question turns, relabel by `name` (not the backend label) so banned
words don't show: `check_kb_status` reads "Looking at what's searchable…" and `refresh_knowledge_base` reads "Syncing new
documents…". Their progress bar stays (open question in the report).
Trust line under the input: "Check each citation before relying on it. Enter to send."

## 3. Header state button (`CoverageButton`)
`Button variant="secondary" size="sm"` at the right of the chat header, at **all** widths. It replaces SyncBadge and the
"Documents" button. Content: a `size-1.5 rounded-full` dot (or `Spinner`), then the word. No number, ever.
| Word | Kinds | Dot |
|---|---|---|
| Syncing | running, adding, firstListing, firstIngesting | Spinner |
| Sync failed | syncFailed, listingFailed, ensureError | `bg-danger` |
| Incomplete | download, unreadable | `bg-warning` (unreadable only: `bg-danger`) |
| Incomplete | waiting, unsupported, scannedPages | `bg-ink-3` |
| Complete | complete | `bg-success` |
| Not synced / No documents | never / empty | `bg-ink-3` |
Loading: `Skeleton h-8 w-28`. `aria-label="Document coverage: {word lowercased}. Show documents"`, `aria-controls="context-panel"`.
`aria-expanded={contextOpen}` is set only below xl. On click it calls `showDocuments({ focus: "top" })`. The target is the
first section heading.

## 4. The panel (`DocumentsPanel`)
The aside keeps today's classes, adds `relative`, and `aria-label` becomes "Documents". Header row `h-14 border-b
border-line px-5`: `<p class="text-meta font-semibold text-ink-2">Documents</p>`, plus a ghost sm Close below xl (unchanged).
Sections are `px-5 py-6`, each after the first has `border-t border-line`, and each starts with an `h2 text-ui font-semibold
text-ink`. There are no boxes, tints or Alerts, except the compact danger Alert for add errors.
**Order.** Fixable, or adding, or an add result showing (and not firstSync): **Get the missing documents → Coverage →
About this case → footer.** Every other kind: **Coverage → About this case → footer.** The footer is unchanged (thread id).

### 4.1 Get the missing documents (`h2#get-missing-docs tabIndex=-1 outline-none`, no count)
Intro `mt-1 text-meta text-ink-2`:
- download > 0: "The CRTC site doesn't let Copilot download these. You can, in your own browser, then add them here."
- unreadable only: "Copilot couldn't read some files. Syncing again often fixes this. You can also add your own copies
  here." Step 1 is not rendered and Step 2 shows without a numeral.
Steps `<ol class="mt-5 space-y-6">`. Each `<li class="grid grid-cols-[20px_1fr] gap-x-3">`. The marker is a 20 px `rounded-sm
text-caption font-semibold` square: **current** `bg-ink text-canvas`, **idle** `border border-line-strong text-ink-3`,
**done** `CheckIcon size=14 text-success` (`aria-label="Done"`). Exactly one marker is current. Step titles are `text-ui
font-medium text-ink`.

**Step 1: "Find this case on the CRTC site."** Body `mt-1 text-meta text-ink-2`: "Open the public proceedings list and
search for this case number."
- Number field `mt-3 flex h-9 items-center rounded-sm border border-line bg-sunken pl-3 pr-1`: `<span class="flex-1
  select-all text-ui font-semibold tabular-nums">2026-259</span>` (`notice_number`), then ghost sm "Copy". On copy it reads
  "Copied" for 2 s. On clipboard failure the confirmation line reads "Couldn't copy. Select the number and copy it."
- `<a>` `buttonClass("secondary","md","mt-2 w-full")`: "Open CRTC public proceedings" + `ExternalLinkIcon`, `href=
  "https://applications.crtc.gc.ca/portail-portal/eng/listes-lists/public-proceedings/18"`, `target="_blank"
  rel="noopener noreferrer"`. After Open it becomes `buttonClass("secondary","sm","mt-2")` "Open the list again". Keep
  the same element and key so focus stays on it.
- Confirmation `<p role="status" class="mt-2 text-caption text-ink-2">`. Copy is chosen by what happened:
  copied only, "Copied 2026-259. Open the list and paste it into the search box." · opened only, "Opened in a new tab.
  Search there for 2026-259, download the files, then come back and add them." · both, "Copied 2026-259 and opened
  the list in a new tab. Paste it into the search box, download the files, then come back and add them."
- Persistence: `sessionStorage["kb-step1:{caseId}"] = {"copied":bool,"opened":bool}`, read on mount and **cleared when an
  add starts**. Opened marks Step 1 done and makes Step 2 current. Before that, Step 1 is current.

**Step 2: "Add the files you downloaded."** A `<label>` holding `UploadIcon`, "Choose files" and an `sr-only` file input
(`multiple`, `accept={UPLOAD_ACCEPT}`). **Current-step emphasis:** `buttonClass("secondary","sm","mt-3")` while Step 1 is
current, and `buttonClass("secondary","md","mt-3 w-full")` once Step 2 is current. Focus ring via `focus-within`
(today's classes). Caption `mt-2 text-caption text-ink-3`: "Or drop them anywhere on this panel. ZIP, PDF, Word, Excel,
PowerPoint, HTML, text or images (PNG, JPG, TIFF)."
- **Disabled while syncing** (`running && !adding`): input disabled, label `cursor-not-allowed border-line bg-sunken
  text-ink-3`, and the caption becomes "You can add files when the sync finishes."
- **Progress** replaces the caption: `Spinner` + "Adding Responses.zip (1 of 2)…". While the server processes it, a 3 px bar
  (`h-[3px] bg-sunken`, fill `bg-ink`) + "Syncing the files you added…". No counts, so this adds no third number.
- **Result** in a `<div aria-live="polite" class="mt-2">` replacing the caption, kept until the next add starts.
  `delta` = change in `embedded`.
  - Full success: `text-meta font-semibold text-ink` "Added 14 files. 14 more documents are searchable." Then a
    `text-caption text-ink-3` line: "12 matched documents on the public record, 2 were new." Singulars: "1 file", "1 more
    document is".
  - Partial: the same lines, then a closed `<details>` with summary `text-meta text-ink-2` "2 files not added". The list
    is `text-caption`: "{name}: {REASONS[reason] ?? reason}". Unsupported types: "{name}: not a file type Copilot can add."
  - No change (`files > 0`, `delta = 0`): "These files were already searchable, so nothing changed."
  - Nothing sendable (all refused): "None of these files can be added. Copilot takes ZIP, PDF, Word, Excel, PowerPoint,
    HTML, text or images."
  - Failure: compact danger Alert. With some added: "{name} couldn't be added: {error}. The files before it were
    added{; N more weren't sent}. Try again, or add the files one at a time." With none added: "The files couldn't be added:
    {error}. Nothing changed. Try again, or add the files one at a time." Network: "Couldn't reach Copilot. Nothing was added."
- On reaching complete, the section stays until the result is cleared by navigation. The scope row turns hairline at once.

### 4.2 Drop anywhere (`DropOverlay`)
Drag handlers live on the aside. React only when `e.dataTransfer.types.includes("Files")`. Keep an enter/leave counter so
child elements don't flicker it. While the page is mounted, `document` `dragover`/`drop` call `preventDefault()` so a missed
drop never navigates away. The overlay is `pointer-events-none fixed inset-y-2 right-2 z-[51] w-[calc(100%-16px)]
sm:w-[384px] xl:w-[344px] flex flex-col items-center justify-center gap-1 rounded-md border-2 border-ink bg-canvas/95`
(`motion-safe:transition-opacity duration-120`). Its text is `text-ui font-semibold text-ink` "Drop to add to 2026-259" and
`text-caption text-ink-3` "ZIP, PDF, Word, Excel, PowerPoint, HTML, text or images". While locked it shows `border-line-strong`,
the text "You can add files when the sync finishes.", and the drop is ignored. It works in every panel state, including complete.

### 4.3 Coverage (`h2#coverage-heading tabIndex=-1` "Coverage")
- **Figure** `mt-2 font-serif font-semibold tabular-nums text-ink`. It is `text-page` when Coverage is the first section
  and `text-title` when it follows the steps, so it doesn't outrank the next action. Content: "12 of 1,558", then the line
  `text-ui text-ink-2` "documents are searchable." Complete: "All 240" / "documents on the public record are searchable."
  firstIngesting: "34 of 120" / "documents synced so far.", plus the 3 px bar. firstListing: no figure, line "Listing the
  documents on the CRTC site…". empty: line only, "Nothing has been filed yet. Copilot syncs this case each time you open
  the chat." never: line "Not synced yet." and secondary sm "Sync now". ensureError with no coverage: line "Couldn't load
  this case's documents."
- **"+N"** after an add with `delta > 0`: `ml-2 text-meta font-semibold text-success` "+14", aria-hidden (the result line
  says it). It stays 8 s. The figure crossfades old to new over 160 ms; under reduced motion it changes instantly.
- **Reason rows** `mt-4`, only rows with count > 0, in this order: Download needed (download), Couldn't be read (unreadable),
  Waiting to sync (waiting), Not supported (unsupported). Each is a `<details>` **closed by default** with `border-t
  border-line`. Summary `grid h-10 grid-cols-[16px_1fr_auto] items-center gap-2 text-meta`: rotating `ChevronRightIcon`,
  `font-medium text-ink` label, `tabular-nums text-ink-2` count right-aligned. Body: today's `DocList` items (title link,
  filer, reason from REASONS) and "…and N more not shown." from `truncated`. Data: `blocked`, `failed`, `pending_docs`, and
  `skipped` minus benign codes. **No Searchable row, no total row.** A last `<details>` "Searchable documents" (no count) lists
  `embedded_docs`.
- **Meta line** `mt-4 flex items-center justify-between text-caption text-ink-3`: "Last synced Nov 29, 14:02"
  (`fmtDateTime` + 24 h time, `title={fullDateTime}`), with ghost sm "Sync again" on the right. Deferred appends
  " · Next automatic sync in 12 min" ("in under a minute" when < 60 s). While running: `Spinner` + "Syncing now…", and the
  button is hidden. Failure detail, when there is one: `mt-2 text-meta text-danger` "The last sync failed: {progress.error}.
  Documents already searchable are unaffected." / "Copilot couldn't get the list from the CRTC site." Sync warnings sit in
  a closed `<details>` "Notes from the last sync".

### 4.4 About this case (`h2` "About this case")
`text-meta font-medium tabular-nums text-ink-2` notice, `mt-1 font-serif text-ui text-ink` title, ghost sm "Notice on the
CRTC site" + ExternalLinkIcon (`source_url` via `safeHref`, `-ml-3 mt-2`). Unchanged content, new position.

## 5. Accessibility
- **Live regions announce real changes only.** ScopeRow keeps an `sr-only role="status"` node. It is written only when
  `kind` (or running/adding) changes, never on number ticks. The text is the full sentence at that moment, with figures.
  The visible row is not live. Step 1's confirmation is `role="status"`. The add result is `aria-live="polite"`. Progress
  text, bars, "+N" and the header word are not live. The `sync.error` line is `role="alert"`.
- **Focus.** `showDocuments` focuses a heading (section 2.1). Open, Copy, Choose files and Try again keep focus where it is,
  and nothing steals it when a step completes. Closing the drawer returns focus to the invoker. CitationPanel behaviour is
  unchanged.
- **Keyboard.** Every action is a real `<button>`, `<a>` or `<label>` + input. Drop is a pointer-only shortcut, and Choose
  files is the keyboard path. `<summary>` rows are native. Escape closes the drawer (unchanged guard for an open source).
- **Contrast.** Text uses ink, ink-2 and ink-3 only (ink-3 #6e6a64 is 5.3:1 on white). Never ink-4 for text. Rules: warning
  #8a5a00 and danger #a81e15 pass 3:1 non-text contrast. The hairline is decorative, because the words carry the state. Colour
  never stands alone: the sentence and the header word state it. The Copy target is h-8 (≥ 24 px). The text actions are
  `min-h-6`.

## 6. Acceptance checklist (engineer and designer check each state at 1440 px, 1024 px drawer open/closed, 375 px)
- [ ] The "X of Y" figure appears **exactly twice** when it exists (scope row + Coverage figure) and **zero** times when it
      doesn't. It never appears in the header, the step headings, the intro, the results or the opening turn's status. Add
      results show only the change.
- [ ] First sync: "34 of 120" in the scope row and the Coverage figure only. The opening turn shows "Thinking…", no bar.
- [ ] No tinted warning box, no `bg-warning-bg` / `bg-danger-bg` / `bg-success-bg` on this page except the add-error Alert.
      No dashed border anywhere. No sticky strip under the header.
- [ ] **One primary button per view**: Ask. Everything in the panel is secondary or ghost.
- [ ] The scope row is visible on a returning chat with no scrolling, at every width, in every kind. It can't be dismissed.
- [ ] The rule colour matches the kind: warning only for download; danger only for unreadable and failures.
- [ ] When fixable, the panel's first section is "Get the missing documents". Otherwise it is Coverage.
- [ ] Open goes to the /18 URL in a new tab. The confirmation names the case number and survives a tab switch and a reload in
      the same tab. It clears when an add starts.
- [ ] Exactly one current step marker. After Open: Step 1 shows a check, Step 2's Choose files is md full width.
- [ ] Dropping files anywhere on the panel shows the overlay naming the case. A drop outside never navigates away.
- [ ] Results read "+N" on the figure and "N more documents are searchable." Reason rows are closed on load.
- [ ] No ZIP links, no interventions link, and none of these words: blocked, upload, knowledge base, check(ed), skipped, pending.
- [ ] "Get the missing documents" with a source open at xl closes the source and focuses the heading. Below xl it opens the
      drawer on it.
- [ ] A screen reader hears one announcement per state change and nothing on progress ticks.
- [ ] `npm run typecheck` and `npm run build` are clean. `SyncStatus.tsx`, `MissingDocs.tsx` and `KnowledgeBase.tsx` are gone.

## 7. Composer states (decision 005)
The input is never disabled. One question can wait in a queue of one. Stop is real (`POST /chats/{id}/turn/cancel`).

| State | Input placeholder | Buttons | Line under the input |
|---|---|---|---|
| Idle | "Ask about this proceeding…" | primary **Ask** (disabled when empty) | "Check each citation before relying on it. Enter to send." |
| Answering | "Ask a follow-up. It sends when this answer finishes." | secondary **Stop**, then secondary **Ask next** (disabled when empty) | "…Enter to queue." |
| Stopping | as Answering | **Stopping…** (disabled) | as Answering |
| One queued | as Answering | **Ask next** disabled; preset chips disabled | "One question is waiting." |

- **Queued bubble**: under the running answer, right-aligned, `border border-line bg-canvas text-ink-2` (the sent-message bubble stays `bg-bubble`). Caption `text-caption text-ink-3`: "Sends when this answer finishes · Edit · Remove". Actions are text buttons (40 px tall on touch, 24 px at md+).
- **Auto-send**: when the answer ends with `final` or `stopped`, the queued question goes straight out; one retry after 1 s on 409/429. If the answer ended in an error it is not sent: "Not sent because the previous answer failed. Send now · Edit · Remove".
- **Edit** appends the queued text to the input (space-separated) and puts the caret at the end. **Remove** drops it. Focus stays in the input after send, queue, stop, edit and remove.
- **Stop** is shown only while answering; Esc does not stop. After the server confirms, the conversation gets an assistant message "Stopped." (no feedback buttons).
- **Preset chips** use the same path as typed text (send when idle, queue when answering).
- **Live region** (one, `sr-only`, polite): "Question queued. It sends when this answer finishes." / "Sending your queued question." / "Queued question removed." / "Answer stopped." / "Your queued question was not sent because the previous answer failed."
