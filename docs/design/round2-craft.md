# Round 2 (craft): critique and revised position

Author: designer-craft. Date: 2026-11-29. Inputs: `kb-cleanup-brief.md` (founder answers and round-2
constraints, binding), `round1-craft.md`, `round1-editorial.md`, `round1-delight.md`, `chat/[id]/page.tsx`,
`ChatPanel.tsx` (composer at lines 359-398), `ui/icons.tsx`, `globals.css` tokens.

## 1. What the other proposals do better than mine
- **Editorial: "sync" as the process word.** The founder's own words are "an incomplete sync", and STATE.md
  says "auto-sync". My "check" fought that. I adopt "sync".
- **Editorial: per-cause reason labels** ("Download needed / Couldn't be read / Waiting to sync / Not
  supported") under the umbrella noun "missing". My "Needs your download" read badly as a row label. I adopt them.
- **Editorial: the figure set large in the panel** and the explicit rule "render exactly twice". It gives the
  panel one answer to read first. I adopt the rule, but at a smaller size (`text-title`, not `text-page`)
  so it doesn't outrank the steps above it.
- **Editorial: a confirmation after Open as well as after Copy.** Mine only confirmed Copy.
- **Delight: a done state on the step markers** (a check replaces the digit) and an ink-filled active
  marker. It shows the next step better than my ink-vs-ink-3 numerals and my sm/md button size swap,
  which also shifted the layout. I adopt the markers and drop the size swap.
- **Delight: acknowledging the return from the CRTC tab** (`visibilitychange` changes the step-2 title). This
  is the one moment she might get lost, and it costs one line of copy. I adopt it, without the wash.
- **Delight: a full-panel drop overlay with words** ("Drop to add to 2026-259"). It is clearer than my outline
  around one list item. I adopt it.
- **Delight: a "+38" delta on the figure.** It reports the change in the same place as the number. I adopt it.
- **Delight: the only one to keep something in the chat column** (the failure strip). That points the right way.

## 2. Where each proposal fails the analyst
**Constraint 1 (incompleteness unmistakable in the chat column within 5 s, without repetition).**
- *Mine:* fails. A 6 px amber dot on a bordered header chip, in the top-right corner, isn't where she looks
  in the first 5 s. Her eyes go to the answer that is streaming and to the box she types in. I even wrote
  that this was my fallback risk.
- *Editorial:* fails harder. Its ghost button has no border, so the dot is the whole signal.
- *Delight:* fails for the common case. The strip appears only for sync failures. A blocked case (45% of documents,
  1,557 of 1,558 on 202605809) gets the same dot as mine.

**Constraint 2 (get-the-documents step at the TOP of the panel when anything is missing).**
- *Mine:* fails. It sits below the case and the table, about 300 px down, and starts below the fold
  once a list is opened.
- *Editorial:* fails. It sits below the masthead and Coverage (headline, ledger, meta).
- *Delight:* comes close but fails. It is above the fold, yet below the case card and Coverage. It also
  puts the steps back in a bordered card, the "box" look the founder called off.

**Other failures.** Delight's lists inside the disclosure are titled "Blocked by the CRTC site", which breaks
its own vocabulary, and its "12/1,558" below sm is not a sentence anyone reads. Editorial's serif `text-page`
headline in a 360 px panel is the loudest thing on the page, even though it isn't the next action.
All three keep the case identity above the fix. The chat header h1 already shows the notice and title, so
in the panel they are a third copy.

## 3. Revised position
**Core idea.** Coverage is stated where she asks her question: one line at the top of the composer, present
in every state, which says what the answers can search, and says "only" when that is not everything.
The panel opens with the fix whenever something is missing, and the explanation and the case come below it.

### 3.1 Chat column: the scope row (place 1 of 2)
- **Where:** inside the composer card in `ChatPanel.tsx`. The `rounded-lg border border-line-strong` wrapper
  becomes a column. On top is the scope row, then a `border-b border-line`, then today's input row (min-h-52, unchanged).
  The focus ring stays on the wrapper. It adds no new sticky element. It lives in the composer that is already
  sticky, so it never scrolls away and is never a banner. It can't be dismissed.
- **Layout:** `flex min-h-9 items-center gap-2 px-4 py-1.5 text-meta`. A 16 px leading glyph slot, then text
  (`flex-1`, wraps to 2 lines below sm, never truncates), then one ghost sm action (`h-7 -mr-2`, `shrink-0`).
- **Gap from the presets row:** unchanged (`mb-3`). The trust line under the input becomes "Check each citation
  before relying on it. Enter to send."

| State (first match) | Glyph | Text | Action |
|---|---|---|---|
| status loading | none | Skeleton `h-4 w-64` | none |
| sync failed / listing failed / ensure error | AlertCircle, danger | **The last sync failed.** Answers search the 12 of 1,558 documents already synced. | Try again |
| first sync, ingesting | Spinner 14 | **Syncing 34 of 120 documents.** Answers use what has synced so far. | Documents |
| first sync, listing | Spinner 14 | **Syncing this case.** This takes up to a minute. | Documents |
| incomplete, Download needed > 0 | AlertTriangle, warning | **Answers search only 12 of 1,558 documents.** The rest are missing. | Get the missing documents |
| incomplete, Couldn't be read only | AlertCircle, danger | **Answers search only 114 of 120 documents.** 6 couldn't be read. | Get the missing documents |
| incomplete, Waiting to sync only | Spinner 14 | Answers search 40 of 120 documents so far. The rest are waiting to sync. | Documents |
| complete | 8 px success dot | Answers search all 1,558 documents on the public record. | Documents |
| empty | 8 px ink-4 dot | No documents on the public record yet. | Documents |
| never synced | 8 px ink-4 dot | Not synced yet. Copilot has nothing to search. | Sync now |

The bold sentence is `font-medium text-ink`, and the rest is `text-ink-2`. Complete, empty and pending states
have no bold. So an incomplete case shows the heaviest text and the only coloured glyph in the composer, right
where she is about to type. The signal comes from the words "only" and "missing", not from a coloured box. A re-sync
keeps the last figure and swaps the glyph for the Spinner. "Get the missing documents" and "Documents" open the
drawer below xl. At xl they close an open source panel (lift `citation` state into the page) and scroll the
aside to top, focusing the top h2. Opening turn: no sync progress (founder default).

### 3.2 Header control
`SyncBadge` is removed and the header carries no number and no dot. At xl there is no control. Below xl the
existing ghost sm "Documents" button stays (FileIcon, `aria-expanded`, `aria-controls`) and its dot is removed.
The scope row is the one status signal, and the header just names the case.

### 3.3 Panel order (aside 360 px at xl; drawer below xl; same content)
1. Header row h-14 `border-b`: h2 "Documents" `text-meta font-semibold text-ink-2`; below xl, ghost "Close".
2. **Get the missing documents** (only if Download needed + Couldn't be read > 0, or while adding, or while a
   result shows): `px-5 pt-5 pb-6`.
3. **Coverage** `border-t border-line px-5 py-6`: h2 "Coverage". Figure `text-title font-semibold tabular-nums`
   "12 of 1,558", then the delta slot. Line `text-meta text-ink-2` "documents are searchable." Then the ledger: closed
   `<details>` rows h-9 `grid-cols-[16px_8px_1fr_auto]`, counts right-aligned, order Download needed / Couldn't
   be read (with ghost "Try again") / Waiting to sync / Not supported / Searchable. Meta line `mt-3`: "Last synced
   29 Nov, 14:02" and ghost sm "Sync again".
4. **Case** `border-t px-5 py-5`: the notice, the title, and "Notice on the CRTC site".
5. Footer: the thread id.
When nothing is missing, the panel starts at Coverage. No tinted container, no Alert except for sync failures.

### 3.4 The two steps
Heading h2 `text-ui font-semibold` "Get the missing documents", `tabIndex=-1`. Body `mt-1 text-meta text-ink-2`:
"The CRTC site doesn't let Copilot download them. You can, in your own browser, then add them here."
List `<ol class="mt-5 space-y-6">`. Each item is `grid grid-cols-[20px_1fr] gap-x-3`. The marker is a 20 px `rounded-sm`
`text-caption font-semibold`: idle `border border-line-strong text-ink-3`, active `bg-ink text-canvas`, done
`CheckIcon` 14 `text-success` (the one new icon). Only one marker is active at a time.

**Step 1 "Find this case on the CRTC site."** Body: "Open the public proceedings list and search for this case
number." Then a field `mt-3 flex h-9 items-center rounded-sm border border-line bg-sunken pl-3 pr-1`
holding `select-all text-ui font-semibold tabular-nums` **2026-259** and a ghost sm text button "Copy" ("Copied" for 2 s).
Then a button `mt-2 w-full` secondary md "Open CRTC public proceedings" with ExternalLinkIcon, which opens the fixed URL in
a new tab. The confirmation sits `mt-2 text-caption text-ink-2 role=status`, kept in sessionStorage until an add starts:
- Copy only: "Copied 2026-259. Paste it into the search box."
- Open only: "Opened in a new tab. Search for 2026-259 and download its files."
- Both: "Copied 2026-259 and opened the list. Paste it into the search box."
Pressing Open marks step 1 done.

**Step 2 "Add the files you downloaded."** When she returns (`visibilitychange` after Open) the title reads
"Back from the CRTC site? Add the files you downloaded." A `mt-3 w-full` secondary md label "Choose files"
(UploadIcon) follows, then a caption `mt-2 text-caption text-ink-3`: "Or drop them anywhere on this panel. ZIP, PDF,
Word, Excel, PowerPoint, HTML, text or images." While she drags, an overlay covers the aside (`inset-2 rounded-md border
border-ink bg-canvas/95`) reading "Drop to add to 2026-259". While a sync runs: "You can add files when the sync
finishes." Progress and the result replace the caption: "Adding Responses.zip (1 of 2)…", then a 3 px bar
"Syncing 40 of 212 files". The result reads **"38 more documents are searchable."** "36 matched missing
documents, 2 were new." The figure shows `+38` in success for 8 s, and the scope row's number updates.
When only failures are left, step 1 becomes "Sync again", with the body "Copilot couldn't read some files.
Syncing again often fixes this."

### 3.5 Vocabulary
sync (Syncing, Last synced, Sync again, Sync failed) · searchable ("Answers search") · missing (umbrella noun,
never counted as one number) · Download needed / Couldn't be read / Waiting to sync / Not supported · add
(Choose files, Adding, Added) · CRTC public proceedings (the list) · public record (the set).
Never in the UI: blocked, check, knowledge base, included, upload, pending, skipped, failed.

### 3.6 Count audit
"12 of 1,558" appears in the scope row and the panel figure: 2 at xl, and 2 below xl when the drawer is open
(the scope row sits behind the scrim). The header shows it 0 times, the steps 0, and results only show the change.
The progress count "34 of 120" appears in the scope row and the panel bar, so 2. Each reason count appears once, in the ledger.

## 4. Deliberately left out
The header badge and its dot. The banner. The bordered steps card. The related-ZIP and interventions links
(not even inside the ledger: one route). Case identity as the first thing in the panel. Auto-copy on Open.

## 5. Risks
- The scope row makes the composer 36 px taller. On a 640 px-tall phone that is real space.
- Removing the header status entirely is my strongest bet. If the 5 s test fails, the fix is copy weight in the
  scope row, not a second surface.
- Which number the CRTC search accepts (notice vs file number) is still untested.
