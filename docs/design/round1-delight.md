# Round 1 (diverge): coverage and missing documents, the "visible progress" proposal

Author: designer-delight. Date: 2026-11-29. Inputs: `kb-cleanup-brief.md` (incl. binding founder answers),
`03-plan-v2.md`, current `page.tsx`, `SyncStatus.tsx`, `MissingDocs.tsx`, `KnowledgeBase.tsx`, `use-case-sync.ts`.

## 0. Core idea
Coverage is one number that lives in one control, the header's coverage button. It always tells the truth,
it opens the fix, and it visibly moves when the user adds documents. The fix is a two-step path in the panel
that tracks where she is: it notices when she comes back from the CRTC tab, and after an upload it marks the
gain on the number itself. The reward for doing the work is the number going up. Nothing in it should feel
like a game.

## 1. Vocabulary (one word each, used everywhere)
- Process: **sync** ("Syncing", "Synced 14:02", "Sync now"). Remove "check", "read", "knowledge base" from visible copy.
- Not searchable yet: **missing**. Why a document is missing is shown as a reason, not as a new word:
  "the CRTC site blocks automated downloads" (blocked), "couldn't be opened" (failed), "waiting to sync"
  (pending), "file type not supported" (skipped).
- Coverage format: **"12 of 1,558 searchable"**. No percentages, no meter.

## 2. Where the coverage number appears (two places, never more)
| Width | Place 1 (always visible) | Place 2 (supporting) |
|---|---|---|
| >= xl | Coverage button in the sticky chat header | Coverage section at the top of the documents panel |
| < xl | The header's "Documents" button becomes the coverage button | Same coverage section inside the drawer |

Removed: the sticky chat `CoverageBanner` for incomplete, first-sync and deferred states; the heading
"Get the N missing documents"; the counts line; the `Summary` line; the "This knowledge base is incomplete"
Alert; sync progress in the opening chat turn. The banner stays **only for failures** (section 6), with no number.
The upload result never repeats the total. It reports what was added, and the number itself shows the gain (section 5).

## 3. Layout

### 3.1 Coverage button (header, replaces `SyncBadge` and, below xl, the "Documents" button)
- Secondary `sm` button, h-8 px-3, `text-meta font-500 tabular-nums`. Contents, left to right: 6 px status dot
  (or 14 px `Spinner` while syncing or uploading), then "12 of 1,558". Below xl, append `ChevronRightIcon` 16.
- Tone shows only in the dot: warning (some blocked), danger (sync failed / any failed), success (complete),
  ink-3 (pending/neutral). The button body stays canvas. A full warning-tinted badge is what made it read as alarm.
- `aria-label="Documents: 12 of 1,558 searchable. Open documents panel"` (state-specific variants in section 6).
- Click: below xl it opens the drawer (as the Documents button does today) with focus on the coverage section
  heading. At xl it scrolls the aside to top, focuses the heading, and **closes an open source panel**
  (the brief says the fix must not be lost when a citation is open). This needs one callback from the page to
  `ChatPanel` (`closeSource`), which is a small lift of `citation` state. The flash outline from
  `getMissing` is kept: 2 px ink outline, 1,200 ms, also shown under reduced motion.

### 3.2 Panel order (aside, top to bottom). The fix is above the fold at 360x720.
1. Header row h-14 "Case" / Close (unchanged).
2. Case card, compacted: `px-5 py-4 border-b border-line`; notice `text-meta font-500 text-ink-2 tabular-nums`,
   title `font-serif text-ui text-ink line-clamp-3` (full title in `title`), ghost sm "Notice on the CRTC site".
3. **Coverage section** `px-5 pt-5 pb-4` (no tint, no border box):
   - H2 `id=coverage-heading tabIndex=-1`: "Documents" `text-meta font-600 text-ink-2`.
   - Figure row `mt-2 flex items-baseline gap-2`: `text-title font-600 text-ink tabular-nums` "12 of 1,558",
     then `text-meta text-ink-2` "searchable", then the delta slot (section 5).
   - Reason line `mt-1 text-meta text-ink-2` (one sentence, no numbers): see states.
   - Meta row `mt-2 flex items-center justify-between`: `text-caption text-ink-3` "Synced 29 Nov, 14:02"
     and ghost sm "Sync now" with `RefreshIcon` (spins while busy). This replaces the panel's secondary "Re-check now".
4. **Add missing documents** (only when `blocked > 0`, or while uploading, or while a result is showing).
   `mx-5 mb-5 rounded-md border border-line bg-canvas`; two step rows separated by `border-t border-line`.
   No warning fill: blocked documents are expected and the user can fix them, so they are not presented as an error.
5. `<details>` "Which documents are missing" (closed by default, per chief of staff), `px-5 border-t border-line`,
   containing the existing four `DocList`s with renamed titles: "Blocked by the CRTC site", "Couldn't be opened",
   "Skipped", "Searchable". All lists closed.
6. Footer "Thread id" (unchanged).

### 3.3 The step rows (the upload block, rebuilt)
Each row: `grid grid-cols-[20px_1fr] gap-x-3 p-4`. Column 1 is the step marker, 20x20, `text-caption font-600
tabular-nums` centred: the digit in `text-ink-2` with a 1 px `border-line-strong` square (`rounded-sm`, not a
circle; v2 retired circles). When the step is done it becomes `CheckIcon` 16 in `text-success`, no border.
The active step's marker is `bg-ink text-white border-ink`. Only one row is active at a time.

**Step 1: Find the case on the CRTC site**
- Title `text-meta font-600 text-ink`: "Find this case on the CRTC site".
- Case number field `mt-2 flex h-9 items-center justify-between rounded-sm border border-line bg-sunken pl-3 pr-1`:
  `<span class="select-all text-ui font-500 tabular-nums text-ink">2026-259</span>` + `IconButton`
  (`aria-label="Copy case number"`, `CopyIcon` 16).
- Button `mt-2 w-full`, secondary md: "Open CRTC public proceedings" + `ExternalLinkIcon`; `target=_blank
  rel="noopener noreferrer"` to the fixed URL. It is secondary because Ask stays the page's only primary.
  The ink step marker shows which step is next.
- Hint `mt-2 text-caption text-ink-3`: "Search for the case number there, then download its files."
- Copy confirmation, `aria-live=polite`, `mt-2 text-caption text-success flex gap-1.5` with `CheckIcon` 12:
  "Copied 2026-259. Paste it into the search box on the CRTC page." It stays visible until an upload starts
  or 15 minutes pass, so it is still there after the tab switch. It is stored in `sessionStorage` so it also
  survives a tab discard.

**Step 2: Add the files here**
- Title "Add the files you downloaded". Body row `mt-2 flex items-center gap-3`: secondary sm
  `<label>` "Choose files" + `UploadIcon` (existing input, same `accept`), then `text-caption text-ink-3`
  "or drop them on this panel".
- Caption `mt-1 text-caption text-ink-3`: "ZIP, PDF, Word, Excel, PowerPoint, HTML, text or images."
- **Drop target is the whole aside**, not a dashed box. On `dragenter`, overlay `absolute inset-2 z-10
  rounded-md border border-ink bg-canvas/95 flex items-center justify-center` with `UploadIcon` 20 and
  `text-ui font-500` "Drop to add to 2026-259". It fades in over 120 ms. While a sync runs the overlay reads
  "Wait for the sync to finish" and drops are ignored.

## 4. First 60 seconds on an incomplete case (202605809, synced before)
- **0 s.** The chat opens. The header shows notice and title, then the coverage button with the last known
  figure "12 of 1,558" and a spinner in place of the dot: we already know the number, so we show it while
  `ensure-fresh` runs. No banner and no progress turn. The opening answer streams under the status
  "Preparing an overview…".
- **~2 s.** The sync finishes or is deferred. The spinner becomes a warning dot (120 ms colour fade).
  The number changes only if it really moved.
- **~10 s.** Priya reads the answer. Its own coverage note (agent, unchanged) is the only other mention.
  She notices the amber dot, or doesn't, and nothing interrupts her.
- **~20 s.** She clicks "12 of 1,558". The panel scrolls to top with the 1,200 ms outline on the coverage
  section. She reads "12 of 1,558 searchable / The rest are missing because the CRTC site blocks automated
  downloads. You can add them yourself." Step 1 is active.
- **~30 s.** She clicks Open. The new tab opens. Step 1's marker turns to a check (160 ms crossfade), step 2's
  marker turns ink, and the copy confirmation appears if she copied.
- **~60 s.** She is on the CRTC site, searching. Nothing changes here until she returns.

## 5. The round trip, with feedback at each step
| Moment | What she sees |
|---|---|
| Copy clicked | Icon swaps to `CheckIcon` for 1,500 ms, then back. Confirmation line appears (160 ms fade). |
| Open clicked | Step 1 done, step 2 active. We set `crtcOpenedAt` (UI state + `sessionStorage`). |
| Returns to the tab (`visibilitychange` to visible, `crtcOpenedAt` set, no upload yet) | Step 2 title changes to "Back from the CRTC site? Add the files you downloaded." The row gets a one-time `bg-sunken` wash that fades to canvas over 160 ms after a 400 ms hold. If the drawer was open, it is still open. If she comes back to a different scroll position, nothing scrolls. We only change copy. |
| Uploading | Step 2 body becomes a 3 px bar (`bg-ink` on `bg-sunken`, width transition 160 ms) and `text-meta text-ink-2 tabular-nums` "Adding 2 of 3 files: Bell_reply.pdf". Header button: spinner + the number. The rest of the panel stays usable. |
| Result: gain | In the coverage figure, the number crossfades 12 → 19 (old fades and moves up 4 px, new comes in; 160 ms). Delta slot shows `text-meta font-600 text-success` "+7" and fades out after 8 s. Step 2 result line `text-meta text-ink-2` with `CheckIcon` success: "Added 7 files. Add more any time." The header button's number updates in the same frame. |
| Result: partial | "Added 5 files. 2 couldn't be opened:" followed by the existing rejected list in a compact warning Alert (max 5 + "and N more"). |
| Result: nothing new | "These 3 files were already searchable." in neutral tone. The number doesn't move and there is no delta. |
| Result: failure | Compact danger Alert, existing strings ("…could not be read… Try again, or upload the files one at a time."). |
| Reaching complete | Dot turns success (160 ms). The coverage reason line becomes "Every document on the public record is searchable." The steps card collapses (grid-rows 1fr→0fr, 160 ms) after the delta fades. This is the most celebration we allow, and it is in proportion: the number is right now. |

Reduced motion: every crossfade, wash and collapse becomes an instant state change, and the text is unchanged.

## 6. Sync states (button label / panel reason line / extras)
| State | Coverage button | Panel reason line | Extras |
|---|---|---|---|
| Loading status | Skeleton 88x32 | Skeleton 2 lines | none |
| Checking (ensure pending, known coverage) | Spinner + "12 of 1,558" | "Checking the CRTC site for new filings." | none |
| First sync, listing | Spinner + "Syncing" | "Syncing this case for the first time. Up to a minute." | none |
| First sync, ingesting | Spinner + "34 of 120" | 3 px bar + "Answers use what's synced so far." | Steps hidden until done |
| Up to date, complete | Success dot + "120 of 120" | "Every document on the public record is searchable." | Meta "Synced 14:02" |
| Deferred | as complete or incomplete | as complete or incomplete | Meta "Synced 14:02 · next check after 14:17" |
| Incomplete, blocked | Warning dot + "12 of 1,558" | "The rest are missing because the CRTC site blocks automated downloads. You can add them yourself." | Steps card |
| Incomplete, pending only | Spinner + "40 of 120" | "The rest are waiting to sync." | none |
| Incomplete, failed (no blocked) | Danger dot + "114 of 120" | "Some files couldn't be opened. Syncing again often fixes this." | "Sync now" becomes secondary sm, the panel's only bordered button |
| Sync failed / listing failed / ensure error | Danger dot + "Sync failed" (number moves to panel only) | Last known figure + "The last sync failed. Answers use the documents already synced." | Chat strip (failures only): danger, h-10, `AlertCircleIcon`, "The last sync failed." + secondary sm "Try again". No number. `role=alert` |
| Empty | Neutral dot + "No documents" | "Nothing has been filed in this case yet." | none |
| Not synced | Neutral dot + "Not synced" | "This case hasn't been synced." | "Sync now" secondary sm |
| Uploading | Spinner + number | unchanged | Step 2 progress (section 5) |

## 7. Narrow screens and drawer
- < xl: the coverage button replaces the "Documents" button in the header, so the header has the title (truncates)
  and one control. Below sm the label drops "of": "12/1,558" stays readable, and the full sentence is in `aria-label`.
- The drawer opens with focus on `#coverage-heading`. The steps card sits within the first ~520 px of the drawer.
- Dropping files works on the open drawer. Below md there is no drag; "Choose files" opens the picker.
- Source panel open below xl: it already sits above the drawer at z-60. Closing it returns her to the steps,
  with state intact (the hook is never unmounted).

## 8. New things, justified
- `CheckIcon` and `CopyIcon` (16, 1.5 px stroke): needed for "copied" and "step done". No existing icon says either.
- UI-only state: `crtcOpenedAt`, `copiedAt`, `delta` (number + expiry), `dragging` on the aside. No new tokens.
- One lifted callback (`closeSource`) so the header button can close the source panel at xl.

## 9. Deliberately left out
- Percentages, meters, rings, confetti, sound, streaks, any "you're X% there" copy. On a regulatory tool the
  number moving is enough reward.
- Toasts, modals, onboarding tours, a "welcome back" banner. The return is acknowledged only by the step-2 copy.
- Related ZIP links and the interventions link: removed from the path (one route to the documents). If there
  is still a reason to keep them, they belong in the closed "Which documents are missing" disclosure. That is
  the founder's call.
- Auto-copying the case number when Open is clicked: tempting, but writing to the clipboard without asking is
  a surprise. Copying stays an explicit action.
- Per-file upload history; dismissing the failure strip; any nagging if she never fixes the gaps.
