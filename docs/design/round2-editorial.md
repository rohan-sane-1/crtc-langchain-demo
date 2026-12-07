# Round 2 (editorial): critique and revised position

Author: designer-editorial. Date: 2026-11-29. Inputs: `kb-cleanup-brief.md` (incl. founder answers and the
round-2 constraints), `round1-editorial.md`, `round1-craft.md`, `round1-delight.md`, `chat/[id]/page.tsx`,
`ChatPanel.tsx`. Presentation only, existing tokens and primitives.

## 1. What the other two proposals do better than mine
**Craft**
- **No single "missing" count anywhere.** The breakdown rows are the only negative numbers, so a heading can't
  disagree with the rows under it. I said this in a builder's note. Craft made it a vocabulary rule, which is stronger.
- **The current step's button is the bigger one** (Step 2 grows from sm to md once Step 1 is opened). Ink versus ink-3
  numerals, which I proposed, is a cue only a typographer notices. A change in size is one an analyst feels.
- **Clipboard failure copy** ("Couldn't copy. Select the number and copy it.") and the `kb:show-documents` event
  that closes an open source. Both are precise and buildable.
- It names its own risk honestly ("Coldness"): an analyst who never looks at the header misses the gap.

**Delight**
- **The number moves.** After an add, the figure crossfades 12 -> 26 and a "+14" sits beside it. That is the
  loop closing on the same figure she read first. My "Searchable went up by 14" explained it; delight shows it.
- **While `ensure-fresh` runs, it shows the last known figure with a spinner** instead of replacing it with "Syncing".
  On a re-sync the number she can trust stays on screen.
- **A failure-only strip in the chat column.** It is the only round-1 idea that put anything in the chat column, and it
  separates our fault from hers by where it appears, not just by colour.
- A done-state check on Step 1, and a drop overlay that names the case ("Drop to add to 2026-259").

## 2. Where each proposal fails the analyst
**All three fail constraint 1, and there is a second fault none of us saw.** Each one leaves a 6 px dot as the only
cue in the chat column. Craft's fallback ("a single non-sticky line above the first answer") would also fail.
`ChatPanel.tsx:268` scrolls the conversation to the bottom whenever it opens. On a returning chat, which is
most chats, a line at the top of the transcript is off screen. To be seen within 5 s, the cue has to sit where the eye
lands, and that is the composer.

- **Mine (round 1).** It fails constraint 2 because the case masthead comes first and the fix comes third. That was my
  blind spot: I treated the panel as a front page to read when it is a desk to work at. The ledger has five
  disclosures, including a "Searchable 12" row, and that row would show the coverage figure a third time.
  The header was "quiet" by design, which constraint 1 now rules out.
- **Craft.** It fails constraint 2: the fix is about 300 px down, under the Documents table. Its table has a
  "Searchable" row and an "On the public record" total, so with the header chip both numbers appear three times at xl.
  It uses "check" for the process, but the code, the CLI and the founder's own word are "sync". The
  related-ZIP question it leaves open is already settled (removed).
- **Delight.** It fails constraint 2 because the fix is fourth, after the case card and the coverage section. It puts
  the fix in a bordered card, which is still a box, and the founder said the upload block "looks off". The chat strip
  shows only on failure, so the most common case (blocked, about 45% of documents) gets nothing in the chat column.
  "12/1,558" below sm reads as a fraction or a date. The "Back from the CRTC site?" copy fires on any tab return,
  including ones that have nothing to do with the CRTC site.

## 3. Revised position
**Core idea.** The coverage sentence is the standing line directly above the place where she asks. It is the last
thing she reads before a question and the first thing she sees when the chat opens, at any scroll position. The
panel leads with the work: when anything is missing, "Get the missing documents" is the first thing in it.

### 3.1 Chat column: the record line
- **Where:** the first row inside the composer's existing sticky block (`ChatPanel.tsx:359`), above the presets. It
  is part of the composer, not a banner over the answers. It never collapses, has no dismiss, and shows for every case chat.
- **Type:** `mb-3 flex flex-wrap items-baseline gap-x-3 gap-y-1 border-l-2 pl-3 py-0.5`, sentence `text-meta text-ink`,
  figure `font-semibold tabular-nums`, action a link-styled button `text-meta font-semibold text-ink underline
  underline-offset-2`. The rule colour carries the tone: warning (hers to fix), danger (ours), `border-line` (fine or waiting).
  There is no fill, icon or dot. A 2 px rule beside a sentence is how a newspaper marks an editor's note: calm, and impossible to miss.

| State | Rule | Sentence | Action |
|---|---|---|---|
| Incomplete, download needed | warning | Answers can see **12 of 1,558** documents on this case's public record. | Get the missing documents |
| Incomplete, only couldn't-be-read | danger | Answers can see **114 of 120** documents. Copilot couldn't read the rest. | Sync again |
| Waiting only (sync running) | line + 14 px Spinner | Answers can see **80 of 120** documents so far. The rest are syncing. | none |
| First sync, listing | line + Spinner | Syncing this case's public record. You can ask now. | none |
| First sync, ingesting | line + Spinner | Syncing: **34 of 120** documents so far. You can ask now. | none |
| Sync failed (any kind) | danger | The last sync failed, so new filings may be missing. Answers can see **12 of 1,558**. | Try again |
| Complete | line | Answers can see all **240** documents on this case's public record. | none |
| Empty | line | Nothing has been filed on this case's public record yet. | none |
| Not synced | line | Copilot hasn't synced this case yet, so answers have nothing to cite. | Sync now |

- "Get the missing documents" opens the panel, or the drawer below xl. It closes an open source first (craft's event)
  and focuses the H2 of 3.3. The sentence has `role="status"` and announces changes of state only, not numbers (today's `liveKey`).
- Below sm the sentence shortens to "Answers can see **12 of 1,558** documents." and the action wraps under it.
- The trust line under the input drops its first sentence: "Check each citation before relying on it. Enter to send."
- The opening turn shows "Thinking…" and no sync progress (founder default).

### 3.2 Header control: a state word, no number
It replaces `SyncBadge` and the below-xl "Documents" button. It is a `secondary sm` button (bordered, so it reads as
a control, unlike today's badge): a 6 px dot, or a Spinner, then `text-meta font-medium`. The words are
**Incomplete** (warning), **Complete** (success), **Syncing** (Spinner), **Sync failed** (danger), **Not synced** and
**No documents** (ink-3). `aria-label="Document coverage: incomplete. Show documents"`. A click does the same as the
line's action. Once the record line has scrolled under a drawer or a source, the word is still there, and the figure is one click away.

### 3.3 Right panel, top to bottom (aside 360 px at xl, drawer below)
Sections `px-5 py-5`, separated by `border-t border-line`. There are no boxes and nothing is tinted.
1. Header row h-14: "Documents" (`text-meta font-semibold text-ink-2`), and below xl a "Close" button.
2. **Get the missing documents.** Shown when download-needed or couldn't-be-read is above 0, while an add runs, or while a result shows.
   H2 `text-ui font-semibold text-ink`, `tabIndex=-1`, with no count. Body `mt-1 text-meta text-ink-2`: "The CRTC site
   doesn't let Copilot download these. You can, in your own browser, then add them here." (Couldn't-be-read
   only: "Copilot couldn't read some files. Add your own copies here." Step 1 is hidden.) Below it is
   `<ol class="mt-4 space-y-5">`, each step `grid grid-cols-[20px_1fr] gap-x-2`, numeral `text-meta font-semibold tabular-nums`.
   - **Step 1: "Find the case on the CRTC site."** Secondary md, full width: "Open the public proceedings list" + external
     icon, `target=_blank rel="noopener noreferrer"`, to the fixed `/public-proceedings/18` URL. Under it, `mt-2`: a
     caption `text-caption text-ink-3` "Search there for", then the CopyField (craft's spec): `select-all text-ui font-semibold
     tabular-nums` "2026-259" and a ghost sm "Copy". After Copy: "Copied 2026-259. Paste it into the search box." After
     Open: "Opened in a new tab. Search for 2026-259, download the files, then come back here." Both are kept in
     `sessionStorage["kb-opened:{caseId}"]` until the next add starts. Once opened, the button shrinks to secondary sm
     "Open the list again" and the numeral becomes a 16 px success check.
   - **Step 2: "Add the files you downloaded."** The "Choose files" `<label>` is secondary sm before Step 1 is used and
     secondary md full width after. Caption: "Or drop them anywhere on this panel. ZIP, PDF, Word, Excel,
     PowerPoint, HTML, text or images." While dragging, the aside shows delight's overlay: "Drop to add to 2026-259".
     While a sync runs: "You can add files when the sync finishes."
   - **Result**, in place of the caption, `aria-live=polite`: "Added 14 files. 14 more documents are searchable."
     Partial: the same line, then a closed `<details>` "2 files not added". No change: "These files were already
     searchable, so nothing changed." Errors use today's compact danger Alert, with "upload" changed to "add".
3. **Coverage.** H2 "Coverage". The headline `font-serif text-page font-semibold tabular-nums` "12 of 1,558", then a
   `text-ui text-ink-2` line "documents are searchable." After an add, the figure crossfades and a `text-meta
   font-semibold text-success` "+14" stays for 8 s (the change is instant under reduced motion). The ledger
   lists missing causes only, each a closed `<details>` with a right-aligned count: Download needed, Couldn't be read,
   Waiting to sync, Not supported. It has **no Searchable row and no total row.** The searchable list is a last disclosure,
   "Searchable documents", with no count. The meta line reads "Last synced 29 Nov, 14:02", with a ghost sm "Sync again".
4. **About this case:** notice, serif title, "Notice on the CRTC site". The chat header's H1 already names the case,
   so it can come last.
5. The thread id footer is unchanged.
When the record is complete, the order is Coverage, About this case, footer.

### 3.4 Vocabulary (the only words)
searchable; missing (in "Get the missing documents" only, never with a number); Download needed / Couldn't be read /
Waiting to sync / Not supported; sync (Syncing, Last synced, Sync again, Sync failed, Sync now); add (Add, Added,
Drop to add; never "upload"); the public record (the case's documents); the CRTC site (the website); the public
proceedings list (that page); Incomplete / Complete (header only). Banned: blocked, need your upload, read, check, knowledge base.

### 3.5 How many places the count appears: two, at every width
The record line and the Coverage headline. The header shows no number. The get-documents heading has none. Results
give the change only. The ledger shows per-cause counts, which are different numbers. At xl both places are visible.
Below xl the drawer and scrim cover the line, so she sees one at a time.

## 4. Risks
- The agent's own coverage note inside answers (a non-goal) may state the figure. A screen audit could then count three.
- The line adds about 28 px to the sticky composer. On a 667 px phone the presets may need to scroll sideways (they already do).
