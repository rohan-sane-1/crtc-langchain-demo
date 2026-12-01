# Spec: honest auto-sync and "Get the missing documents"

Date: 2026-11-29. Brief: `docs/product/kb-sync-ux-brief.md`. Constraint: decision 001 (no bypassing
robots.txt or Cloudflare). This is a focused change to `chat/[id]/page.tsx`, `KnowledgeBase.tsx` and one
new component. It is not a redesign: only existing tokens, `Alert`, `Badge`, `Button`/`buttonClass` and icons.

## 0. One structural change
The sync state is lifted out of `KnowledgeBase` into a hook, `useCaseSync(caseId)`, called once in
`chat/[id]/page.tsx`. It owns ensure-fresh, polling, `upload()`, `start()` and the ensure-fresh result.
Three places read it: the header badge (portal no longer needed), the new `CoverageBanner` in the chat
column, and the panel. One source of truth means the banner, badge and panel can never disagree.
Numbers use `toLocaleString("en-CA")` (1,558). `missing = total_docs_on_record - embedded`.

## 1. Layout
**Chat column.** `CoverageBanner` sits directly under the sticky 56px chat header, sticky at `top-14`,
`z-10`, full column width with a 1px bottom `border-line`. Content is centred at `max-w-[720px]` with
the same `px-4 sm:px-6` as the messages, so it lines up with the answers it qualifies. It goes above
the messages, not above the composer: the composer already carries the presets and the footer note, and
the warning should be read before the answer, not after it.
Banner anatomy: `Alert` styling (tone colours, `rounded-none border-x-0 border-t-0`, `px-4 py-3`),
icon, then one bold sentence and one plain sentence in `text-meta`. On the right: a secondary
`sm` button for the action and a ghost `IconButton` (ChevronDownIcon/ChevronLeftIcon) to collapse or expand.
Collapsed it is one 40px line: icon, the bold sentence, and the action. It never fully hides while the
case is incomplete. Collapsed state is kept in `sessionStorage` per case and resets when `embedded` or
`total_docs_on_record` changes.

**Right panel, new order (top to bottom):**
1. Panel bar "Case" (unchanged).
2. **Get the missing documents** block (only when blocked + failed + skipped > 0).
3. Case identity (notice number, title). Relabel its link from "View on CRTC site" to
   "Notice on the CRTC site" so it is not confused with the documents page link.
4. "Documents for this case" + "Re-check now", summary line, progress, alerts (as today).
5. Document lists: Blocked by the site (open), Failed (open), Skipped, Searchable. Searchable moves
   last: the panel's job here is the gap, not the inventory.
6. Thread id (unchanged).

## 2. States and copy
B = chat banner, H = header badge, P = panel block "Get the missing documents". Z = missing, X = embedded,
Y = total_docs_on_record.

| State | Condition | H | B | P |
|---|---|---|---|---|
| Checking | ensure-fresh in flight, or `listing` on a synced case | neutral, Spinner, "Checking" | only if incomplete (incomplete copy) | if gaps |
| First sync | `record_state: not_synced` and running | neutral, Spinner, "Reading 34 of 120" | neutral | no (nothing known yet) |
| Up to date, complete | `complete` and no error | success dot, "Complete" | none | no |
| Incomplete | not `complete` | warning dot, "12 of 1,558 searchable" | warning | yes |
| Sync failed | `state: error` | danger dot, "Sync failed" | danger | if gaps |
| Listing failed | `last_result.status: listing_failed` | danger dot, "Sync failed" | danger | if gaps |
| Deferred | ensure-fresh `deferred` | as per coverage | as per coverage | as per coverage |
| Empty record | `record_state: empty` | neutral, "No documents" | neutral, compact | no |
| ensure-fresh error | request rejected or network | danger dot, "Not checked" | danger | if gaps |
| Upload running | upload POST in flight or ingest after it | neutral, Spinner, "Reading upload" | unchanged | progress in block |

**Banner copy** (bold sentence first; action label in brackets):
- First sync: **Reading this proceeding's documents for the first time: 34 of 120.** Answers given
  before this finishes will only use what has been read so far.
  (Listing phase: **Checking the CRTC public record for this proceeding.** This takes up to a minute.)
- Incomplete: **Only 12 of 1,558 documents are searchable.** Answers can miss what is in the other
  1,546. [Add missing documents]
- Incomplete, all remaining are pending (no blocked/failed/skipped): **Only 40 of 120 documents are
  searchable so far.** The other 80 are still being read. (no action)
- Sync failed: **The last document sync failed.** Answers use the 1,204 documents already read;
  anything filed since 12 Nov 2026 may be missing. [Try again]. If also incomplete, the second sentence
  becomes "Only 1,204 of 1,558 documents are searchable." and the action is [Add missing documents]
  with "Try again" in the panel.
- Listing failed: **The CRTC public record could not be checked.** This proceeding may have newer
  documents than the 1,204 shown. [Try again]
- ensure-fresh error: **Could not check this proceeding for new documents.** Answers use the 1,204
  documents already read. [Try again] (retries ensure-fresh, not a full sync).
- Empty record: **This proceeding has no documents on the public record yet.** Copilot has nothing to
  search until documents are filed. (no action; dismissable fully, since nothing is hidden)

**Deferred** is not a banner state; it is the panel's "last checked" line:
"Last checked 10:42. Checks again in 12 min." (`retry_after` rounded up to whole minutes; under one minute,
"Checks again in under a minute.") Coverage decides everything else.

**Panel summary line** (existing `Summary`, unchanged format) plus, when the case is complete:
"Every document on the public record is searchable."

## 3. "Get the missing documents" block
Container: `rounded-md border border-warning-line bg-warning-bg p-4 space-y-3` (danger tokens if only
`failed` and no `blocked`). Heading `h3` `text-ui font-semibold text-ink`, `tabIndex={-1}`, id
`get-missing-docs`:

**Get the 1,546 missing documents**

Why (one sentence, `text-meta text-ink-2`): "The CRTC site does not allow automated downloads of these
files, but you can download them in your own browser and add them here."

Counts line (`text-caption text-ink-2 tabular-nums`): "1,540 blocked by the site · 4 failed · 2 skipped".

**Step 1. Download them from the CRTC site** (`text-meta font-medium`)
- Primary `sm` link button, `target="_blank" rel="noopener noreferrer"`, `ExternalLinkIcon`:
  "Open this case's documents on the CRTC site" -> `documents_page_url`.
- Hint under it (`text-caption text-ink-3`): "Download the ZIP of all documents, or the individual files."
- For each `related_zip_links` item, a secondary `sm` link with `DownloadIcon`: its `text`, or
  "Related documents (ZIP)" if `text` is empty. Max 3 shown, then "and 2 more related ZIPs" expands the rest.
  Group label above them: "Or download these ZIPs directly:". Omitted when the list is empty.
- All URLs pass through `safeHref`. These are plain links opened by the user; the app never fetches them.

**Step 2. Add them here**
- Drop zone: the whole step 2 area, `rounded-md border border-dashed border-line-strong bg-canvas
  p-4 text-center`. On dragover: `border-ink bg-hover`. Text: "Drop a ZIP or files here" and a
  secondary `sm` button "Choose files" (`UploadIcon`), which is a `<label>` wrapping the hidden input.
- `accept=".zip,.pdf,.docx,.doc,.xlsx,.xls,.pptx,.html,.htm,.txt,.png,.jpg,.tif"`, `multiple`.
  Several files are uploaded one after another (one POST each), never in parallel.
- Caption: "ZIP, PDF, Word, Excel, PowerPoint, HTML, text, or images (PNG, JPG, TIFF). We match each
  file to the list below."
- A dropped file with another extension is refused before upload: "Not added: notes.rtf is not a
  supported file type."

**Upload progress and result** sit directly under the drop zone, in an `aria-live="polite"` region:
- Sending: Spinner + "Uploading Filings-2026-259.zip (1 of 2)…"; drop zone and button disabled.
- Reading (sync-status running after upload): 3px bar + "Reading your upload: 14 of 40 files".
- Result (`uploaded`), success tone `Alert`-style line with `success-line` border:
  "Added 38 of 40 files: 35 matched listed documents, 3 added as new." If rejected, a warning
  `Alert compact` follows: "2 files could not be read:" and a list of the first 5, `name: reason`
  (reason via `REASONS`), then "and 4 more."
- `upload_failed`: danger `Alert`: "The upload could not be read: {error}. Nothing was changed. Try
  again, or upload the files one at a time."
- 429: danger `Alert`: "You have uploaded or synced several times recently. Please wait a few minutes."
The banner and badge update from the same refreshed coverage, so a successful upload visibly shrinks Z.

**Banner action -> block.**
- xl and up (panel visible): set the aside's `scrollTop` to 0 (smooth unless reduced motion), then
  focus `#get-missing-docs`. The block's outline gets a 2px `ink` focus ring for 1.2 s, then the normal
  `:focus-visible` rules apply.
- Below xl (panel is a hidden drawer, opened by "Documents"): the action calls `setContextOpen(true)` with
  a focus target. The drawer effect focuses `#get-missing-docs` instead of the Close button. Close and
  Escape still return focus to the "Documents" button; if the drawer was opened from the banner, focus
  returns to the banner action instead.
- Below xl, the "Documents" header button gets a warning dot (the Badge dot, `bg-warning`) while
  incomplete, so the drawer itself signals it holds the fix.

## 4. Tone and visual rules
- Tone map: incomplete = warning; any failure (sync, listing, ensure-fresh, upload) = danger;
  first sync and empty = neutral; complete = success, in the badge only. No new colours.
- Impossible to miss: the banner is sticky, the numbers are in the bold sentence, and the badge carries
  "X of Y". Not alarmist: no red for blocked documents (they are expected, not an error), no modals, no
  icons beyond the existing Alert icon, no exclamation marks, and every message says what still works.
- Motion: only the progress bar width (150ms `ease-standard`) and the 1.2 s focus ring. Respect
  `prefers-reduced-motion`.
- Contrast (computed by hand from tokens, WCAG 2.x): warning `#8a5a00` on `#fdf6e7` is about 5.5:1, danger
  `#a81e15` on `#fdf1f0` about 6.6:1; both pass AA for `text-meta`. `ink-3` captions on `warning-bg`
  must be checked; if under 4.5:1 use `ink-2`.
- Accessibility: the banner is `role="status"` (polite) for neutral/warning and `role="alert"` only
  when it first changes into a danger state. Announce changes in state, not every progress tick: the
  live text says "Reading documents" and the count is updated in a non-live span every 2 s. The collapse
  button has `aria-expanded` and `aria-label="Hide details"` / "Show details". The drop zone keyboard
  path is the "Choose files" button; drag-and-drop is an addition, never the only way.
- Copy rules: numbers are always "X of Y documents", never percentages; "searchable" means embedded,
  everywhere.
- Fix stale copy in `REASONS.unsupported_type`: "A file type that is not read." (the old list of
  "PDF, DOCX and HTML" is no longer true).

## 5. Not doing
- Any automated fetch of blocked files, by the browser or the server (decision 001).
- New pages, a settings screen, or an upload history.
- Per-document upload (matching to one listed row); matching stays server-side.
- Changes to the agent, its answers, or the answer coverage note.
- Toasts, modals, or browser notifications.
- A full dismiss of the incomplete banner.
