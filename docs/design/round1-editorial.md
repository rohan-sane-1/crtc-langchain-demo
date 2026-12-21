# Round 1 (editorial): document coverage and missing documents on the chat page

Author: designer-editorial. Date: 2026-11-29. Inputs: `docs/product/kb-cleanup-brief.md` (incl. founder
answers), `docs/design/03-plan-v2.md`, current `SyncStatus.tsx`, `MissingDocs.tsx`, `KnowledgeBase.tsx`,
`chat/[id]/page.tsx`, `use-case-sync.ts`. Presentation only. Existing tokens and primitives only.

## 0. Core idea
Coverage is a headline, not an alarm: one short line in the chat header says how much of the record the
answers can see, and the right panel opens like the front page of a case file, with the case, then the
same figure set large with its breakdown, then a plain two-step "get the missing documents" list.
No tinted boxes, no banner, no dashed drop zone: hierarchy comes from type, hairlines and order.

## 1. Information hierarchy and where the fact lives
1. **How much the answers can see.** "12 of 1,558 searchable". Place A: the chat header, at every width.
2. **Why, and whether she can fix it.** A breakdown of the missing documents by cause, in the panel,
   directly under Place B: the same figure set large (`font-serif text-page`). Only these two places
   show it. No sentence anywhere else repeats total, searchable or missing counts.
3. **How to fix it, when she chooses.** Below the breakdown, only when something needs her download.

Rule for builders: the figures `embedded` and `total` render exactly twice (header, panel headline).
Upload results speak in deltas ("up by 14"), never in totals. The breakdown shows per-cause counts
(`counts.blocked` etc.), never `total - embedded`, so the numbers in one view always add up.

## 2. One vocabulary
| Idea | Word | Never |
|---|---|---|
| Answers can use it | **searchable** | read, included, embedded |
| On the record, not searchable | **missing** (as the section noun only) | blocked, need your upload, not included |
| Why it is missing | **Download needed** / **Couldn't be read** / **Not supported** / **Waiting to sync** | blocked by the site, failed, skipped, pending |
| Our process | **sync** (Syncing, Sync again, Last synced, Sync failed) | check, re-check, read, knowledge base |
| The CRTC's list | **the public record** | the site, the portal |

Blocked = warning tone (expected, hers to fix). Failed = danger (ours, retry). Pending = neutral with
spinner (wait). Skipped = ink-4 dot (nothing to do).

## 3. Chat column
- **Delete `CoverageBanner`** entirely. The conversation starts directly under the header.
- **Header control** (replaces both `SyncBadge` and the below-xl "Documents" button): one ghost sm button
  at the header's right, `gap-2`, 6 px status dot (or 14 px Spinner while busy), text `text-meta font-500
  text-ink tabular-nums`. `aria-controls` the aside; below xl `aria-expanded`. Click: at xl, scroll the
  aside to top and focus the "Coverage" heading (no flash ring); below xl, open the drawer focused on it.
  If a source panel is open, the click closes it first (chat page lifts `citation` state or ChatPanel
  takes an `onSourceClose` hook; engineering choice). Below sm the trailing word hides (`max-sm:sr-only`).
- **Opening turn**: no sync progress (founder default). It shows "Thinking…" like any turn.
- Agent answer coverage note: unchanged (non-goal).

Header copy, first match wins (visible text; the sr-only suffix after the slash completes it):
| State | Dot | Text |
|---|---|---|
| status loading | none | Skeleton 120x20 |
| upload running | Spinner | `12 of 1,558 searchable` / ", adding your files" |
| first sync, ingesting | Spinner | `Syncing 34 of 120` |
| first sync, listing or ensure pending | Spinner | `Syncing` |
| sync failed / listing failed / ensure error | danger | `Sync failed · 12 of 1,558` (first sync: `Sync failed`) |
| re-sync running | Spinner | `12 of 1,558 searchable` / ", syncing" |
| never synced, idle | ink-3 | `Not synced` |
| empty | ink-3 | `No documents yet` |
| complete | success | `All 240 searchable` |
| incomplete | warning | `12 of 1,558 searchable` |

## 4. Right panel (aside, 360 px at xl, drawer `sm:w-[400px]` below), top to bottom
Every section `px-5`, separated by `border-t border-line`. No coloured backgrounds except Alerts for
failures. Section headings `text-meta font-600 text-ink-2` (as "Case" is today).

**4.1 Header row** h-14 (unchanged): "Case"; below xl ghost "Close".

**4.2 Masthead** `py-4`: notice `text-meta font-500 text-ink-2 tabular-nums` "2026-259"; title
`font-serif text-ui text-ink mt-1`; ghost sm link "Notice on the CRTC site" + external icon, `-ml-3 mt-2`.
The case comes first: you read what this is before what is wrong with it.

**4.3 Coverage** `py-5`, `<section aria-labelledby>`:
- H2 "Coverage" (`tabIndex=-1`, focus target).
- Headline `mt-2`: `<p>` with `<span class="font-serif text-page font-600 tabular-nums text-ink">12 of 1,558</span>`
  and a line below `text-ui text-ink-2`: "documents on the public record are searchable."
  Complete: "All 240" / "documents on the public record are searchable."
- Ledger `mt-4`, only when something is missing: one `<details>` per non-zero cause, order Download
  needed, Couldn't be read, Waiting to sync, Not supported, all **closed** by default. Summary row h-9,
  `grid grid-cols-[16px_1fr_auto] items-center gap-2`: chevron (rotates 90 deg), title with 6 px dot
  `text-meta text-ink`, count `text-meta tabular-nums text-ink-2` right-aligned. Rows separated by
  `border-t border-line`. Open: existing DocList items (title link, filer, reason caption), first 50, then
  "…and 1,490 more not shown." The searchable list is the last row, "Searchable", success dot, closed.
- Meta line `mt-3 flex items-center justify-between text-caption text-ink-3`: "Last synced 29 Nov, 14:02"
  (full time in `title`) and ghost sm "Sync again" with refresh icon (spins while busy; disabled while busy
  with text "Syncing…"). Deferred: "Last synced 29 Nov, 14:02 · Next sync in 4 min" and no button.
- Live region: the H2's sibling `sr-only role=status` announces state changes only, numbers stripped
  (keep today's `liveKey` approach from `SyncStatus.tsx`).

**4.4 Get the missing documents** `py-5`, rendered when `counts.blocked > 0`, or an upload is running,
or an upload result exists. H2 "Get the missing documents" (`text-ui font-600 text-ink`). Under it,
`mt-1 text-meta text-ink-2`: "The CRTC site doesn't let Copilot download these. You can, in your own
browser, then add them here." Then an `<ol class="mt-4 space-y-5">` of two steps. Each step is
`grid grid-cols-[24px_1fr] gap-x-2`: numeral `text-ui font-600 tabular-nums` (current step `text-ink`,
the other `text-ink-3`), body column.

Step 1. Title `text-ui font-500 text-ink` "Find the case on the CRTC site". Body `text-meta text-ink-2 mt-1`:
"Open the public proceedings list, search for this case number, and download its documents."
- Case-number field `mt-3 flex h-9 items-center rounded-sm border border-line bg-sunken pl-3 pr-1`:
  `<span class="flex-1 select-all text-ui font-500 tabular-nums text-ink">2026-259</span>` and a ghost
  sm button "Copy" (no icon). After copy, the button reads "Copied" for 2 s, and the step's
  confirmation line (below) appears. `aria-label="Copy case number 2026-259"`.
- `mt-3` secondary md link-button, full width, "Open the public proceedings list" + external-link icon,
  `target="_blank" rel="noopener noreferrer"`, href
  `https://applications.crtc.gc.ca/portail-portal/eng/listes-lists/public-proceedings/18`.
- Confirmation `mt-2 text-caption text-ink-2`, `role=status`, shown after Open or Copy and kept for the
  life of the page (UI state, plus `sessionStorage["kb-opened:{caseId}"]` so a reload keeps it):
  after Open: "Opened in a new tab. Search for 2026-259, download the files, then come back here."
  after Copy only: "Copied 2026-259. Paste it into the search box on the CRTC list."
  Once either is shown, step 2's numeral turns ink and step 1's turns ink-3.

Step 2. Title "Add the downloaded files". Body: "Drop them anywhere on this panel, or choose them."
- `mt-3` secondary md `<label>` "Choose files" + upload icon (hidden file input, `UPLOAD_ACCEPT`).
- Caption `mt-2 text-caption text-ink-3`: "ZIP, PDF, Word, Excel, PowerPoint, HTML, text or images."
- **Drop target is the whole aside**, not a dashed box. While dragging files over it: the 4.4 section
  gets `outline outline-2 outline-ink outline-offset-[-8px] rounded-md bg-hover` and step 2's title reads
  "Drop to add them to this case". Locked (sync running): button disabled, caption replaced by
  "You can add files when the sync finishes."
- Progress and result replace the caption, in one `aria-live=polite` slot (§5).

Why one secondary, not primary: Ask stays the view's only primary (03-plan §4). The path's "next step"
is signalled by the ink numeral, not by a red button competing with the composer.

**4.5 Footer**: "Thread id: …" unchanged.

## 5. States in the panel (header copy is in §3)
| State | Coverage section | Get-docs section |
|---|---|---|
| Loading | Skeleton h-7 w-40 + two h-4 lines | hidden |
| First sync, listing | Headline "Syncing"; line "Looking for this case's documents on the public record. This takes up to a minute." | hidden |
| First sync, ingesting | Headline "34 of 120" / "documents synced so far."; 3 px bar (`bg-ink` on `bg-sunken`) `mt-3`; caption `truncate text-ink-3` current file name. Line `mt-2 text-meta text-ink-2`: "You can ask now. Answers use what has synced." | hidden |
| Re-sync running | Headline as before; meta line "Syncing new filings…" + Spinner, button disabled | locked (see 4.4) |
| Up to date (complete) | "All 240" / "documents on the public record are searchable." No ledger, no alert. | hidden |
| Deferred | as its coverage state; meta line per 4.3 | as its coverage state |
| Incomplete, only pending | headline + ledger with "Waiting to sync"; line "The rest will be searchable when the sync finishes." | hidden |
| Incomplete, blocked | headline + ledger | shown |
| Sync failed | headline + ledger; danger Alert `mt-4` title "The last sync failed" body "New filings may be missing. What is already searchable is unaffected. ({error})" + secondary sm "Try again" | shown if blocked > 0 |
| Listing failed | danger Alert "Couldn't reach the CRTC public record. New filings may be missing." + "Try again" | as coverage |
| Ensure error | danger Alert "Couldn't check this case for new filings: {message}." + "Try again" | as coverage |
| Empty | Headline "No documents yet" (serif page) / "Nothing has been filed on this case's public record. Copilot syncs again each time you open the chat." | hidden |
| Never synced, idle | Headline "Not synced" / "Copilot has nothing to search for this case yet." + secondary sm "Sync now" | hidden |
| Sync warnings[] | compact warning Alerts under the meta line, existing text | — |

Upload slot (step 2), in order of appearance:
- Sending: Spinner + "Uploading Responses.zip (1 of 2)…" `text-meta text-ink-2`.
- Server reading: 3 px bar + "Syncing Responses.zip: 40 of 212 files" (`tabular-nums`).
- Success `text-meta text-ink`, success dot leading: "Added 14 files. Searchable went up by 14."
  Second line `text-caption text-ink-3`: "12 matched missing documents; 2 were new to the record."
  At the same moment the headline figure gets a 1.2 s `bg-success-bg` wash (static under reduced motion).
- Nothing searchable: warning dot, "None of these files could be added, so coverage did not change."
- Rejected files: `<details>` closed, summary "3 files couldn't be read", items "{name}: {REASONS}".
- Refused type: "Not added: notes.key is not a supported file type." (one line each, max 3, then "and 2 more").
- Upload failed: danger Alert compact, existing sentences (files already added are unaffected).
- Rate limit: danger Alert compact "You've added or synced several times recently. Try again in a few minutes."
The result stays until the next upload or reload; there is no dismiss.

## 6. Narrow screens and the source panel
- Below xl the header control opens the drawer and focuses "Coverage"; nothing else differs. The drawer
  is the drop target. Copy and Choose files are 40 px tall below md (`max-md:h-10`).
- Below sm the header control shows "12 of 1,558" with the word "searchable" sr-only; the H1 truncates first.
- Source panel open (any width): it still covers the context column, but the header control stays visible
  and closes it, returning to Coverage. Upload progress and the step-1 confirmation survive because the
  aside never unmounts (03-plan §7.1).

## 7. Deliberately removed
- Sticky coverage banner, its collapse/dismiss state and sessionStorage key.
- `SyncBadge` as a separate badge, and the separate "Documents" button (merged into one header control).
- The tinted warning card around the fix; the dashed drop zone inside it; the "Step 1." / "Step 2." label
  text (numerals do the work); the primary red "Open this case's documents" button.
- The `related_zip_links` list and "and N more related ZIPs" (unverified destination; the founder's path
  is the public proceedings list).
- `KnowledgeBase` H2 "Documents for this case", the `Summary` dot-joined line, the "This knowledge base is
  incomplete" Alert, the open-by-default "Blocked by the site" list, the "Re-check now" secondary button.
- Opening-turn "Checking knowledge base… 34/120" and the 1.2 s flash ring on the block.

## 8. Open questions
- Which identifier does the public proceedings search accept: notice "2026-259" or file "202605809"?
  The client only has `notice_number`; I show that.
- Removing the ZIP shortcut assumes the list page offers the files; confirm after the founder's test.
