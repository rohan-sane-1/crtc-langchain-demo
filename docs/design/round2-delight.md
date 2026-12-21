# Round 2 (critique): coverage and missing documents, delight position

Author: designer-delight. Date: 2026-11-29. Inputs: `kb-cleanup-brief.md` (founder answers and round-2
constraints), `round1-delight.md`, `round1-craft.md`, `round1-editorial.md`, `ChatPanel.tsx` (composer
block), `chat/[id]/page.tsx`.

## 1. What the other two do better than mine
**Craft**
- The table whose rows *are* the document lists is cleaner than my coverage section plus a separate
  `<details>` holding four more lists. It removes a layer and makes every count line up on one right edge.
- "The current step is the bigger one" (step 2 goes from `sm` to `md` once step 1 is opened) shows
  what to do next through size, so it doesn't need my filled ink marker. I'm adopting it.
- Clipboard failure copy ("Couldn't copy. Select the number and copy it."). I forgot that case.
- They were honest in §9 that the chip-only chat column might feel cold. That is exactly the founder's complaint.

**Editorial**
- The ledger counts each cause separately and never shows `total - embedded`, so numbers in one box
  always add up. My reason-line approach also met this, but theirs is a rule a builder can't get wrong.
- "Download needed" is a better label than my "Blocked by the CRTC site". It describes her next action,
  not our limitation.
- The confirmation shows after **Open**, not only after Copy, and it carries the case number: "Opened in a
  new tab. Search for 2026-259…". Open is the click everyone makes and Copy is optional, so the reminder
  belongs to Open. Mine only confirmed Copy.
- The masthead argument ("what this is before what is wrong with it") is right for the panel in general. It just
  loses to constraint 2 when something is missing.

## 2. Where each of the three fails the analyst
| | Constraint 1: unmistakable in the chat column within 5 s | Constraint 2: get-the-documents at the top |
|---|---|---|
| **Delight (mine)** | Fails. A dot inside a header button is peripheral. I wrote "she notices the amber dot, or doesn't", which admits it. The red strip appeared only on failure, so the common case (blocked) had less signal than the rare one. | Fails. The steps came third, after the case card and the coverage section. |
| **Craft** | Fails. Same chip-and-dot. At xl the chip and the panel table sit in the same right-hand 400 px, so both statements are in the corner she isn't reading. | Fails. Fourth section, about 300 px down. When the table is opened it slides further. |
| **Editorial** | Fails hardest. It uses a *ghost* button, which is quieter than either chip. | Fails. It comes after the masthead and the coverage ledger. |

The shared mistake: all three took "say it once" to mean "say it at the edge". During the first five seconds
her eyes move between the streaming answer and the composer, the centre column. None of us put anything there.

## 3. Revised position
**Core idea.** The coverage figure moves into the chat column and is attached to the composer. Every
question she asks is framed by how much the answer can see. The header control stops carrying the
number and becomes the "Documents" door with a status dot. When anything is missing, the panel opens on the fix.

### 3.1 Chat column: the coverage line
Placement: inside the existing sticky composer block (`ChatPanel.tsx`), as the first row above the
preset chips. It is not a new sticky band and it adds nothing above the answers. Markup is a `<p>` with
`flex items-center gap-2 mb-3 text-meta`, a 6 px dot, the text, then a text button.

| State | Dot | Copy (bold = `font-600 tabular-nums text-ink`) | Action (text button, underline on hover) |
|---|---|---|---|
| Incomplete, download needed | warning | "Answers can see **12 of 1,558** documents in this case." | "Get the rest" |
| Incomplete, couldn't be opened only | danger | "Answers can see **114 of 120** documents. 6 couldn't be opened." | "Sync again" |
| Sync failed (any) | danger | "The last sync failed. Answers can see **12 of 1,558** documents." | "Try again" |
| First sync, syncing | Spinner 14 | "Syncing **34 of 120** documents. You can ask now; answers use what has synced." | none |
| First sync, listing / ensure pending | Spinner 14 | "Syncing this case for the first time…" | none |
| Re-sync running (known coverage) | Spinner 14 | the incomplete or complete copy, unchanged | as that state |
| Complete | none | `text-caption text-ink-3`: "Answers can see all **240** documents in this case." | none |
| Empty / not synced | none | `text-caption text-ink-3`: "No documents on the public record yet." / "This case hasn't been synced." | "Sync now" (not synced only) |

- Text tone: the incomplete and failed rows use `text-ink`, and the complete row uses `text-ink-3` caption.
  The asymmetry is deliberate: "all good" whispers and "you can't see most of it" speaks. There's no fill
  and no border, so it doesn't read as an Alert.
- "Get the rest" opens the panel on the steps, closes any open source panel first (craft's
  `kb:show-documents` event or a lifted `citation` state, whichever engineering prefers), and focuses the
  "Get the missing documents" heading. Below xl it opens the drawer.
- The trust line under the input shrinks to "Check each citation before relying on it."
- Below sm the line wraps to two lines and never truncates. The number is the reason it exists.
- **Arrival motion, once per chat open**, when coverage first resolves to incomplete or failed: the line
  rises 4 px and fades in (200 ms, `ease-standard`). The dot then plays a single halo (a 6 px ring that
  scales to 16 px and fades out, 600 ms). It never loops and never repeats when the number changes.
  Under reduced motion the line simply appears. This is the "within 5 s" cue. It works by being the one
  thing that moved, not by being loud.
- **Gain after adding files:** the number crossfades 12 → 19 (old rises 4 px and fades, new enters, 160 ms).
  `text-meta font-600 text-success` "+7" appears after it and fades after 8 s. The reward shows up where
  she will type her next question.

### 3.2 Header control
Secondary sm button "Documents" with a 6 px dot (same tone as the coverage line) or a Spinner. **No number.**
`aria-label="Documents. 12 of 1,558 searchable. Open panel"`, which screen readers don't count as visible
repetition. At xl it scrolls the aside to top and closes a source. Below xl it opens the drawer.

### 3.3 Panel order (xl aside and drawer, identical)
1. Header row h-14 "Case" / Close.
2. **Get the missing documents** (shown when `blocked + failed > 0`, while adding, or while a result shows), `px-5 py-5`:
   H2 `text-ui font-600` "Get the missing documents" (no count), then a reason `text-meta text-ink-2`:
   "The CRTC site doesn't let Copilot download these. You can, in your own browser."
3. Case: notice, serif title, "Notice on the CRTC site". The chat header already names the case, so this can come second.
4. **Coverage**: editorial's figure `font-serif text-page` "12 of 1,558" / "documents are searchable", then
   craft's table rows, all closed: Download needed, Couldn't be opened, Waiting to sync, Not supported,
   Searchable. Then a meta row: "Last synced 14:02" and ghost "Sync again".
5. Footer thread id.
When nothing is missing, section 2 is not rendered and the panel reads case, coverage, footer.

### 3.4 The two steps (`<ol>`, numerals `text-ui font-600`; the current step is ink and `md`, the other ink-3 and `sm`)
**1. Find the case on the CRTC site.** Secondary md, full width: "Open CRTC public proceedings" +
external icon (fixed URL, new tab). Beneath it, caption "Search there for", then the case-number field
(`bg-sunken h-9`, `select-all` "2026-259", ghost "Copy").
- After Copy, the button reads "Copied" for 1,500 ms. After Open, step 1 gets a success check, step 2
  becomes current, and one `role=status` line appears and stays (UI state + `sessionStorage`):
  "Opened in a new tab. Search for 2026-259, download the files, then come back here." If she copied,
  the line reads "Copied 2026-259. Paste it into the search box, download the files, then come back here."
  Copy failure: "Couldn't copy. Select the number and copy it."

**2. Add the files you downloaded.** `<label>` "Choose files" + upload icon, then caption "or drop them on
this panel. ZIP, PDF, Word, Excel, PowerPoint, HTML, text or images."
- On return (`visibilitychange` to visible after Open, no add yet) the title becomes "Back? Add the files
  you downloaded." It's the only acknowledgement. Nothing scrolls and nothing else moves.
- Drag over the aside: full-panel overlay, `border-ink bg-canvas/95`, "Drop to add to 2026-259" (120 ms fade).
  While a sync runs: "You can add files when the sync finishes."
- Adding: a 3 px bar plus "Adding 2 of 3: Bell_reply.pdf". Result, one line in `aria-live`:
  "**+7 searchable.** 6 matched missing documents, 1 was new." Partial: a closed `<details>` "2 files
  couldn't be opened". None: "No change. These files were already searchable." Error: compact danger Alert.
- Reaching complete: section 2 collapses (grid-rows, 160 ms) after the "+N" fades. The coverage line turns to the
  quiet complete copy. That is all the celebration it gets.

### 3.5 Vocabulary
**searchable** (answers can use it), **missing** (only in "Get the missing documents"), **sync** (process),
**add** (her upload). Cause labels: Download needed, Couldn't be opened, Waiting to sync, Not supported.
Never use these: blocked, read, check, knowledge base, need your upload, included.

### 3.6 How many places show the count
**Two at every width:** the composer coverage line and the panel coverage figure. Below xl the drawer covers
the line, so only one is visible at a time. The header shows no number. Upload results show only the delta.
Risk: the agent's own coverage note in the opening answer (out of scope) may state the figure too. If the
screen audit counts it, it becomes a third mention.

## 4. Deliberately left out
Looping pulses, count-up tickers, confetti, percentages, and the old sticky band above the answers. Also any
copy that nags if she never adds files, and auto-copy on Open.
