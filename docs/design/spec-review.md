# Designer review: build of `docs/design/spec.md` (chat coverage cleanup)

Reviewer: designer-editorial. Date: 2026-11-30. Method: code reading only. I had no shell and no browser, so
nothing below was seen rendered at 1440 / 1024 / 375 px, and my edits are not type-checked.

## Verdict
The build follows the spec closely. One function (`lib/coverage-state.ts`) feeds every surface, so the scope row, header
word and panel can't disagree. Nothing has to be fixed in code before the founder sees it. There is one must-do: open it
in a browser at the three widths before anyone says it works.

## Engineer's deviations
1. **Trust line contains "Check". Accepted.** My ban list was aimed at the system describing its own machinery
   ("checking knowledge base"). An instruction to the reader is different, and the spec gave that exact line. The ban now
   covers coverage, sync and add surfaces only. The same reasoning covers the backend's "Checking citations…" status on
   question turns, which still shows.
2. **"You can add files when the sync finishes." while adding. Accepted with a copy fix.** The Step 2 caption is never
   reached while adding (progress replaces it), so only the overlay showed this text. During an add, "the sync" names the
   wrong thing. The overlay now reads "Copilot is still adding your last files. Drop these when it finishes."
3. **Figure fades in only when not syncing. Accepted.** A crossfade on 2 s polls would flicker. Reduced motion is handled
   by the global rule in `globals.css`.
4. **Failure kinds read "all 240". Accepted.** It uses the same denominator rule as the complete sentence.
5. **Searchable list drops "No reason recorded." Accepted.** Searchable documents have no reason, so the line was noise.

**Unreported deviation, accepted:** question turns also ignore `progress` events, so they show no bar. The spec had kept
the bar as an open question. Dropping it keeps the figure to exactly two appearances.

## Checklist
| Item | Result |
|---|---|
| Figure exactly twice / zero | Pass (code). Header has no number. Results show only +N and the change. The "1 of 2" in the adding line counts files, not coverage. |
| First sync: figure in scope row + Coverage only; opening turn "Thinking…", no bar | Pass (code). |
| No tinted boxes, dashed borders or sticky strip | Pass. Only the add-error Alert, plus ChatPanel's existing chat-error Alert, which is not a coverage surface. |
| One primary button: Ask | Pass. |
| Scope row always visible, never dismissed | Pass (code). **Not seen at 375 px**, where the sticky block is tallest. |
| Rule colour by kind | Pass. |
| Fixable means steps come first | Pass. |
| Open goes to /18 in a new tab; confirmation persists and clears on add | Pass. Middle-click doesn't mark Step 1 as opened (no `auxclick`). Minor. |
| Exactly one current marker; after Open, Step 2 is md and full width | Pass. |
| Drop anywhere shows the overlay; a stray drop never navigates | Pass (code). Not tried in a browser. |
| +N and "N more documents are searchable."; reason rows closed | Pass. |
| No ZIP links, interventions link or banned words | Pass after fix 2 below. Deviation 1 accepted. |
| Get missing with a source open: closes it and focuses the heading | Pass (code). See fix 4. |
| One announcement per state change | Pass (code). The sr-only node also announces once on load. Acceptable. |
| typecheck / build clean; old files gone | Old files are gone. Typecheck and build were **not run by me**. |

## Fixes I made (none type-checked)
1. `components/DropOverlay.tsx`: new `adding` prop with the add-specific locked copy. `DocumentsPanel.tsx` passes `adding={st.adding}`.
2. `components/GetMissingDocs.tsx`: the rejected-file fallback no longer prints the raw `r.status`, which could be
   "skipped". It now reads "Copilot couldn't add this file."
3. `GetMissingDocs.tsx`: a no-change result with rejected files used to claim "These files were already searchable". It now
   reads "No new documents are searchable." (the "N files not added" list follows).
4. `GetMissingDocs.tsx`, `Coverage.tsx`: removed `outline-none` from the two focus-target headings. The spec said the focus
   outline is the cue, but `outline-none` suppressed it. The base `:focus-visible` rule now shows it for keyboard users only.

## Should-fix (not blocking)
- After a successful add that completes the case, Step 1 goes back to "current" (its state was cleared when the add
  started) while nothing is missing. Fix: when `download === 0`, show Step 1 as done.
- The `coverage-state.ts` fallback `searchable < record ? "waiting"` can say "waiting to sync" when the waiting count is 0.
- The deferred "Next automatic sync in N min" is computed once and doesn't count down.
- A single failed status poll (`statusError`) turns the row into "couldn't look for new filings".
