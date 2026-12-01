# Design review: KB sync banner, badge and "Get the missing documents"

Date: 2026-11-29. Reviewer: designer (author of `docs/design/kb-sync-spec.md`).
Files: `frontend/lib/use-case-sync.ts`, `components/SyncStatus.tsx`, `components/MissingDocs.tsx`,
`components/KnowledgeBase.tsx`, `lib/reasons.ts`, `app/chat/[id]/page.tsx`.
Verdict: **ship after the must-fixes.** Structure, copy and ordering are faithful to the spec; the
remaining problems are in multi-file upload honesty and hidden/chattering assistive-tech content.

**Not verified:** I had no shell in this session, so `npm run typecheck` was NOT run after my edits
and nothing was run in a browser. Everything below is from reading the code.

## Must-fix (engineer)
1. **Multi-file upload can claim "Nothing was changed" when something was.** `upload()` breaks on the
   first `upload_failed`, and the success line is suppressed whenever `failedError` is set. If file 1
   was added and file 2 failed, the user is told nothing changed. Record the failing file name and
   show both: the success line for what was added, then "{name} could not be read: {error}. The
   other files were not affected. Try again, or upload the files one at a time." Say what remaining
   files were not sent.
2. **Collapsing banner stays in the accessibility tree.** When the banner closes, `last` keeps
   rendering inside a 0-height `overflow-hidden` wrapper: stale "Only 12 of 1,558..." remains readable
   by screen readers inside `role="status"`, and its buttons stay tabbable. Put `inert` (or
   `aria-hidden` plus `tabIndex=-1`) on the wrapper when `!shown && !loading`, or unmount on
   `transitionend`.
3. **Banner announces every tick on an incomplete case that is updating.** The incomplete bold
   sentence contains `embedded`, so each 2 s poll during a re-sync re-announces it via `role="status"`.
   Spec: announce state changes, not counts. Keep the live region to stable text (for example the
   tone plus "Only some documents are searchable") and move numbers into a non-live span, or throttle.
4. **Upload while a sync is running returns 409.** The drop zone and "Choose files" are only disabled
   during an upload, not while `sync.running` (very likely during first open, because ensure-fresh
   starts a sync). Disable both while running, with the caption "You can add files when the current
   check finishes."
5. **Duplicate error alerts in the panel.** `sync.error` is shown in `MissingDocs` and again in
   `KnowledgeBase` (`error && !uploading`). Separate upload errors from start errors, or show once.

## Should-fix
- No `documents_page_url`: step 1 shows the hint with no link. Fall back to `source_url` labelled
  "Open this proceeding on the CRTC site", or hide the hint.
- `statusError` with no status and ensure OK gives no banner (badge says "Not checked"). Use the
  ensure-error danger banner for it too.
- Badge shows "Sync failed" while a new sync is running if the previous `last_result` was
  `listing_failed`; check `running` first for listing failure.
- `retryAfter` null in deferred renders "in 0 min"; omit the second sentence.
- Drop zone `dragleave` fires on child elements and flickers the highlight; check `relatedTarget`.
- The banner's "Read them now" and "Try again" errors only appear in the panel; on drawer layouts
  the user sees nothing happen.

## State-by-state check
| State | H | B | P | Result |
|---|---|---|---|---|
| Checking | "Checking" + spinner | incomplete copy only if incomplete | if gaps | Pass |
| First sync | "Reading 34 of 120" / "Checking" in listing | neutral, both copies exact | hidden (gaps 0) | Pass |
| Complete | "Complete" success | none | none | Pass |
| Incomplete | "12 of 1,558 searchable" warning | exact copy; pending-only variant exact, no action | yes | Pass (see MF3) |
| Sync failed | "Sync failed" danger | exact after my fix; incomplete variant correct | if gaps | Pass |
| Listing failed | "Sync failed" | exact | if gaps | Pass |
| Deferred | per coverage | per coverage | per coverage | Pass after my fix to the line |
| Empty | "No documents" | neutral, compact, dismissable | none | Pass |
| ensure-fresh error | "Not checked" danger | exact, retries ensure-fresh | if gaps | Pass |
| Upload running | "Reading upload" | unchanged | progress in block | Pass |

- Never fully hidden while incomplete: yes. Collapse keeps icon, bold sentence (with the numbers) and
  action; only empty is dismissable. Collapse resets when `embedded/total` changes.
- Block is first in the panel, after the "Case" bar. Heading `#get-missing-docs`, `tabIndex=-1`. Primary
  link goes to `documents_page_url`, ZIPs to `related_zip_links`, all through `safeHref`, `target="_blank"
  rel="noopener noreferrer"`, max 3 then "and N more related ZIPs". Copy exact.
- Wide: scrolls the aside to top and focuses the heading, with the 1.2 s ring. Drawer: opens with focus on
  the heading; Close/Escape returns focus to the banner action when opened from it, else "Documents".
- No hard-coded colours in any reviewed file (grep for hex/rgb/hsl: none). All tokens exist in `globals.css`.
- `REASONS.unsupported_type` updated as specified. Case link relabelled "Notice on the CRTC site".

## Deviations
- **Banner height animates 150 ms: accepted.** It stops the conversation jumping, uses `ease-standard`
  and is off under reduced motion. Must-fix 2 applies to it.
- **Captions in warning/danger blocks use ink-2: accepted.** By my calculation ink-3 (#6e6a64) on
  warning-bg is about 5.0:1, so it would pass. ink-2 is stronger, still in the system, and more
  readable on a tinted surface. Keep it.
- **Neutral "not read yet" banner with "Read them now": accepted.** Without it a never-synced case
  whose auto-sync did not start would look silent, which is the exact failure in the brief. Copy is in
  the house voice.
- **One combined result, ingest awaited between files: accepted** (matches "one after another"), but
  see must-fix 1 for the partial-failure case.
- **Collapse state in sessionStorage: accepted.** It is what the spec says.

## Small fixes I made
1. `SyncStatus.tsx`: sync-failed second sentence now matches the spec ("...already read; anything filed
   since 12 Nov 2026 may be missing.").
2. `page.tsx`: the 1.2 s focus ring now also shows under reduced motion. It is a focus cue, not motion,
   and the heading is `outline-none`, so without it keyboard users had no indicator.
3. `page.tsx`: the "Documents" warning dot used `aria-label` on a bare span (not reliably read). It is
   now `aria-hidden` with an `sr-only` "(incomplete)".
4. `KnowledgeBase.tsx`: removed `aria-live` from the summary line and the progress line, which
   re-announced every 2 s poll. The banner and the upload region carry the state announcements.
5. `KnowledgeBase.tsx`: the deferred line replaces the "Last checked" line instead of sitting beside it
   with a second, different "Last checked" time. It now uses the last real sync time, not the time of
   the deferred request.
