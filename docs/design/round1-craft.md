# Round 1 (craft): document coverage and the missing-documents round trip

Author: designer-craft. Date: 2026-11-29. Inputs: `docs/product/kb-cleanup-brief.md` (incl. founder answers),
`docs/design/03-plan-v2.md`, current `SyncStatus.tsx`, `MissingDocs.tsx`, `KnowledgeBase.tsx`, chat page.

## 0. Core idea
Coverage is one control in the chat header ("12 of 1,558 searchable") and one table in the panel whose rows
are both the breakdown and the document lists. Fixing a gap is one plain, numbered two-step section under
that table. It has no tinted box and no permanent drop zone, and only one emphasised button at a time.

Flow (blocked case, wide screen): read the header chip -> see "Needs your download 1,546" in the panel ->
press "Open CRTC public proceedings" -> copy 2026-259 -> search and download there -> come back -> "Choose files"
(or drop anywhere on the panel) -> read "38 more documents are searchable." The chip counts up.

## 1. Vocabulary (used everywhere: chip, panel, upload result, chat status, trust line)
| Idea | Word | Never use |
|---|---|---|
| embedded, answers can use it | **searchable** | read, included, synced |
| blocked by robots/Cloudflare | **Needs your download** | missing, blocked by the site, need your upload |
| failed in our pipeline | **Couldn't be read** | failed |
| pending | **Waiting to be read** | still being read, pending |
| skipped (type/size rules) | **Skipped** | |
| the whole sync process | **check** ("Checking", "Checked 10:42", "Check again") | sync, re-check, read them now |
| the user's upload | **add** ("Adding files", "Add the files you downloaded") | upload (except the file-type caption) |
The negative count is never shown as one "missing" number, so a heading can't disagree with its rows (brief
problem 3). The rows add up to the total.

## 2. Where the coverage fact appears (max two places per view)
1. **Header chip** (always visible in the sticky header, every width). It replaces both `SyncBadge` and the
   "Documents" button.
2. **Panel table** (section 3.2). At xl it sits next to the chip. Below xl it lives only in the drawer,
   which covers the header, so it appears once.
Nothing else states it: no banner, no summary line, no "incomplete" Alert, no count in the get-documents heading,
and the opening chat turn shows no progress. The upload result reports the **change** ("38 more"), not the
new total.

### 2.1 Chip spec
`Button variant="secondary" size="sm"` (h-8 px-3 radius-sm text-meta) with a 6 px `rounded-full` status dot
(or 14 px Spinner) before the text, `tabular-nums`. The existing Badge stays for other uses; this one has to
be a button because it opens the drawer. Below sm the word "searchable" is dropped ("12 of 1,558").
- **Below xl**: opens the drawer, with `aria-expanded` and `aria-controls="context-panel"`. Focus lands on the panel's
  "Documents" h2.
- **At xl**: scrolls the aside to the Documents section and focuses its h2 (today's `getMissing`). If a source
  is open it closes it first (see 5.3).
- `aria-label` = visible text + ". Show documents".

| State (first match) | Dot | Text |
|---|---|---|
| status loading | Skeleton `h-8 w-32` | - |
| ensure error, no status | danger | Not checked |
| sync `error` or `listing_failed` | danger | Check failed |
| adding (upload in flight) | Spinner | Adding files |
| never checked, running, ingesting | Spinner | Checking 34 of 120 |
| never checked, running, listing / ensure pending | Spinner | Checking |
| never checked, idle | ink-4 | Not checked yet |
| empty record | ink-4 | No documents yet |
| already-checked case, running (re-check) | Spinner | 12 of 1,558 searchable (number stays) |
| complete | success | All 1,558 searchable |
| incomplete | warning | 12 of 1,558 searchable |
Deferred has no state of its own: the chip shows coverage, and the deferral appears only in the panel's status line.
On a completed upload, the chip and the panel's "Searchable" row get `bg-success-bg` for 1.2 s (160 ms in/out).
Under reduced motion there is no flash, and the result line (4.5) carries the change.

## 3. Right panel (aside, 360 px at xl; drawer below xl)
Gutters `px-5` (as today). Sections are separated by `border-t border-line` and padded `py-6`. Inside a section,
heading to body is 12 px (`space-y-3`) and steps are 16 px apart. Row height is 36 px (`h-9`). No tinted containers.

### 3.1 Order, top to bottom
1. Header row h-14 `border-b`: h2 "Case" (`text-meta font-semibold text-ink-2`). Below xl it also has a ghost sm "Close"
   (unchanged).
2. **Case**, `px-5 py-5`: notice `text-meta font-medium text-ink-2 tabular-nums`, title `font-serif text-ui`, then
   a ghost sm link "Notice on the CRTC site" with an external icon. Identity comes first, which fixes brief problem 4.
3. **Documents** (3.2).
4. **Get the documents yourself** (section 4). Shown only when `blocked + failed > 0`, or while adding, or while a result is shown.
5. Footer "Thread id: ..." (unchanged).

### 3.2 Documents section
- Title row `flex items-center justify-between h-8`: h2 **"Documents"** (`text-ui font-semibold`,
  `tabIndex=-1`, the focus target). On the right is one ghost sm button whose label follows the process (3.3).
- Status line `text-caption text-ink-3 mt-1` (3.3).
- **Table**: a `<div role="list">` of rows. Each row with items is a `<details>`. Summary:
  `grid h-9 grid-cols-[16px_8px_1fr_auto] items-center gap-2`, holding a chevron-right (rotates 90 deg, 160 ms), a 6 px dot,
  the label `text-meta text-ink`, and the count `text-meta font-medium tabular-nums text-ink` right-aligned. Rows
  without items (Waiting) get an empty chevron cell, so every count lines up in one right edge.
  Order and defaults: **Searchable** (success dot, closed) / **Needs your download** (warning dot, closed, per
  the founder default) / **Couldn't be read** (danger dot, closed, with a ghost sm "Try again" in the count column
  before the number) / **Waiting to be read** (ink-3 dot; Spinner while running) / **Skipped** (ink-4 dot, closed).
  Rows with a count of 0 are not rendered.
  Total row (not a disclosure): `border-t border-line h-9`, label "On the public record" `text-ink-2`, count
  `font-semibold`.
- Opened lists: today's `DocList` items (title link, filer, reason caption), `pl-6`, unchanged content,
  plus the "...and N more not shown." line.

### 3.3 Status line and button, by state
| State | Status line | Button |
|---|---|---|
| idle, checked | Checked {fmtDateTime} | Check again |
| deferred | Checked {time} · next check in 12 min ("in under a minute") | Check again |
| ensure pending / listing | Spinner + "Checking the public record…" | Checking… (disabled) |
| ingesting | 3 px bar (`bg-sunken`, `bg-ink` fill, full width, `mt-2`) + "Reading 34 of 120 · {current}" | Checking… (disabled) |
| sync failed | compact danger Alert: "The last check failed ({error}). Searchable documents are unaffected." | Try again |
| listing failed | compact danger Alert: "The CRTC public record couldn't be checked, so new filings may be missing." | Try again |
| ensure error | compact danger Alert: "Couldn't check for new documents: {message}." | Try again (calls `retryEnsure`) |
| never, idle | "Not checked yet. Copilot has nothing to search." | Check now |
| empty | "No documents on the public record yet. Copilot checks again each time you open this chat." | Check again |
| complete | Checked {time}. Every document is searchable. | Check again |
| rate-limited / start error | compact danger Alert with today's string | Check again |
`warnings[]` render as compact warning Alerts under the status line. Failures are the only red in the panel.
Warning (amber) appears only as dots, so "yours to fix" never looks like "our fault".

## 4. Get the documents yourself: the round trip
Section `px-5 py-6 border-t`. It doesn't scroll away from the table: it is directly below it, and the
lists are closed by default, so at xl it starts about 300 px from the top of the panel.

**4.1 Heading and reason.** h3 "Get the documents yourself" `text-ui font-semibold`. Body `text-meta text-ink-2`:
"The CRTC site doesn't allow automated downloads. You can download the files in your own browser and add them here."
If only failures are left (blocked = 0), the body is instead "Copilot couldn't read some files. Try again above, or
add your own copies here." and Step 1 is hidden.

**4.2 Steps.** `<ol class="mt-4 space-y-4">`. Each `li` is `grid grid-cols-[20px_1fr] gap-x-2`, with the numeral in
`text-meta font-semibold tabular-nums` (ink for the current step, ink-3 for others). No circles or connectors.

**Step 1: "Find this case on the CRTC site"** (`text-meta font-medium text-ink`)
- Button `secondary md` (h-9), full width: "Open CRTC public proceedings" + external icon. It links to
  `https://applications.crtc.gc.ca/portail-portal/eng/listes-lists/public-proceedings/18`, with
  `target="_blank" rel="noopener noreferrer"`. It only opens the page.
- Below it (`mt-2`): `text-caption text-ink-3` "Search there for".
- Case-number field: `flex h-9 items-center rounded-sm border border-line bg-sunken pl-3 pr-1`, holding
  `<span class="flex-1 select-all text-ui font-semibold tabular-nums text-ink">2026-259</span>` and a ghost sm
  button "Copy" (aria-label "Copy case number 2026-259"). After a click the label is "Copied" for 2 s, and a
  `text-caption text-ink-2 mt-1` line under the field reads **"Copied 2026-259. Paste it into the search box."**
  That line stays until the next add starts, so it is still there when she comes back. Clipboard failure:
  "Couldn't copy. Select the number and copy it." `aria-live="polite"` sits on that line only.
- After "Open..." is pressed, the UI state `opened[caseId]` is saved in sessionStorage. Step 1's button
  becomes `secondary sm` and a caption appears: "Opened in a new tab. Download the case's files there, then come back."

**Step 2: "Add the files you downloaded"**
- Before Step 1 has been opened, this is `secondary sm`. After that, it is `secondary md` full width, so the
  current step is always the bigger one. Content: a `<label>` styled as a button, with the upload icon and the text
  "Choose files". The file input attributes are unchanged.
- Caption `text-caption text-ink-3 mt-2`: "Or drop them anywhere on this panel. ZIP, PDF, Word, Excel,
  PowerPoint, HTML, text or images."
- Drop target = the whole aside. During `dragover`, the Step 2 `li` gets `outline-2 outline-dashed outline-ink
  outline-offset-4 bg-hover rounded-md` and its label reads "Drop to add". Nothing dashed is visible at rest.
- Locked while a check runs: the button is disabled, with the caption "You can add files when the check finishes."

The red primary button stays the composer's "Ask". The panel shows hierarchy through size and order, not a second red button.

**4.3 Adding (in progress).** It replaces Step 2's button in place, so the layout doesn't move:
"Adding {name} (1 of 3)…" with a Spinner. Once the server is ingesting, a 3 px bar plus "Reading 34 of 120 files". The chip shows "Adding files".

**4.4 Result** (`mt-3`, `aria-live="polite"`), one line:
- Success: `text-meta text-success`, "**38 more documents are searchable.** 36 matched the record, 2 were new."
  It is plain text with no box. The change shows in the flashing row and chip.
- Partial: the same line, then a `<details>` "2 files not added" (`text-meta text-ink-2`) listing `name: reason`
  (first 5, then "and N more.").
- Unsupported type: it joins that list ("not a supported file type"), so it doesn't get its own Alert.
- Upload or read error: compact danger Alert (today's strings, with "uploaded" changed to "added").
- No change (0 embedded): `text-meta text-ink-2` "No new searchable documents. The files may already be here."

## 5. Narrow screens and the source panel
**5.1 Drawer (below xl).** The content and order are the same, `w-full sm:w-[400px]`. The chip is the only opener.
Escape and the scrim close the drawer, and focus returns to the chip. The drawer state is in memory, so switching
tabs to the CRTC site and back leaves it open. After a reload, `opened[caseId]` restores the step state.
**5.2 Touch.** Below md the buttons and the Copy control are 40 px tall. Drop is not mentioned: below md the caption
drops its first sentence.
**5.3 Citation open at xl.** The source panel still covers the context column, but the chip stays visible in the
header. Pressing it closes the source and lands on Documents. Mechanism: the chip dispatches a
`kb:show-documents` window event and ChatPanel's existing `setCited(null)` listens for it. This adds one internal
listener and doesn't change any props (engineering may prefer to lift the state).

## 6. Chat column changes
- No `CoverageBanner`. The conversation starts right under the 56 px header.
- First turn: the streaming status reads "Waiting for the document check…" and has no progress bar or counts.
  The header chip owns progress.
- Trust line: "Copilot searches this proceeding's searchable documents. Check each citation before relying on it.
  Enter to send."
- The agent's own coverage note inside answers is unchanged (non-goal).

## 7. Tokens and components
No new tokens. The chip, the case-number field and the table are compositions of `Button`, `Skeleton`, `Spinner`,
`Alert` (compact) and `<details>`, using the existing spacing (4 px unit; 8/12/16/20/24 used) and `tabular-nums`.
There is one new small composition, `CopyField` (field plus Copy button), and nothing else gets a box.
Motion is limited to the chevron rotation, the progress bar width and the 1.2 s success flash, all 160 ms or less per transition.

## 8. Deliberately removed
- `CoverageBanner` and its collapse, dismiss and sessionStorage logic.
- The separate "Documents" header button (now the chip).
- The tinted warning box around the fix, the dashed drop zone, the "Drop a ZIP or files here" box, the
  counts line, the "Get the 1,546 missing documents" heading, and the panel summary sentence.
- The "This knowledge base is incomplete" Alert and the complete-state sentence as a separate paragraph.
- The interventions-page primary link (`documents_page_url`) and the hint "Download the ZIP of all documents".
- The `related_zip_links` list and "and N more related ZIPs". **This needs a founder call**: it may be the
  fastest path on some cases, but it is a second route with up to four more buttons.
- The progress in the opening chat turn, and the second and third progress displays.
- The words "blocked", "missing", "sync" and "pending" from the UI.

## 9. Open questions and risks
- **Which number does the CRTC search accept?** I show `notice_number` (e.g. 2026-259). The 30-minute test
  in the brief should confirm whether the list finds a case by notice number or by file number (202605809).
- **Do the counts add up?** I assume embedded + pending + blocked + failed + skipped = total. If not, the total
  row has to say "On the public record" with the gap unexplained, and engineering must check `coverage`.
- **Coldness.** Without a banner, an analyst who never looks at the header may miss the gap. The amber dot on a
  bordered chip is the only cue in the chat column. If 5-second recognition fails in the test, the fallback is
  a single non-sticky line above the first answer, not the old sticky banner.
