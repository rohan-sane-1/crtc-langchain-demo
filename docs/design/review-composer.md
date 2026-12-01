# Review: composer (decision 005, spec section 7)

Reviewer: designer-craft. Date: 2026-11-30. Method: read `ChatPanel.tsx`, `ui/Button.tsx`, `globals.css` against spec
section 7 and latency-plan M5. Not seen in a browser; widths are reasoned from the classes (caption 12 px, ui 14 px).

## What is right
- Copy matches the spec exactly: both placeholders, Ask / Ask next / Stop / Stopping…, both under-input lines, the queued
  captions ("Sends when this answer finishes · Edit · Remove", "Not sent because the previous answer failed. Send now · Edit
  · Remove"), and all five live-region strings.
- The input is never disabled. Esc is not bound. Edit appends with a space and puts the caret at the end.
- The queued bubble is `border-line bg-canvas text-ink-2`, sits under the running answer, and becomes a `bg-bubble`
  bubble when it sends. The actions are 40 px tall on touch and 24 px at md+.
- The scope row is the first child of the sticky block (ChatPanel.tsx:519).
- Stop and Ask next are both `h-9`, so there is no vertical shift when Stop appears or disappears.
- An empty chat shows the preset chips and an enabled input. No opening turn runs.

## Open question: Stop with a question queued
**Keep the build: send the queued question after "Stopped."** This matches spec section 7 ("ends with `final` or
`stopped`"). The usual reason to press Stop while something is queued is "skip this, answer my next question". A user who
wants silence has Remove, one tap away and visible on the same screen. Two fixes make it legible:
- The two announcements collide. `announce("Answer stopped.")` (:323) is overwritten by `announce("Sending your queued
  question.")` (:342) before its 50 ms timer fires, so only the second is read. When both apply, announce one string:
  "Answer stopped. Sending your queued question." (must-fix, below).
- While Stop is pending and a question is queued, the queued caption could read "Sends when this answer stops". This is
  optional.

## Must-fix
1. **Focus is lost after Stop.** ChatPanel.tsx:356-367, :550. Clicking Stop focuses the Stop button. That button then
   becomes disabled ("Stopping…") and unmounts when the turn ends, so focus drops to `body`. The spec says focus stays in
   the input after Stop. Call `focusInput()` at the start of `stop()`.
2. **A failed queued question is auto-sent later without consent.** ChatPanel.tsx:338-339. In the failed state the user
   can still type and press Ask (:396-398, because `streaming` is false). When that answer ends, `next` is the *failed*
   item, and `outcome !== "error"` sends it. Guard with `next && !next.failed`. While a turn runs, hide "Send now"
   (:503). Today it renders, and `sendQueuedNow` silently ignores it (:423).
3. **Lost "Answer stopped." announcement.** ChatPanel.tsx:323 + :342; see the open question above. Also clear the
   pending timer in `announce` (:215-218) so that rapid calls always leave the newest message rather than racing.

## Should-fix
4. **The placeholder is clipped at 375 px.** ChatPanel.tsx:545. Input width ≈ 317 − Stop 54 − Ask next 100 − gaps 16 ≈
   147 px, and ≈ 115 px during "Stopping…". It shows about "Ask a follow-up. It s". Use "Ask a follow-up…" below sm
   (pick the string with a `matchMedia` check or a CSS-hidden twin label). The under-input line already says it queues.
5. **Width jump between Stop and Stopping….** ChatPanel.tsx:550. The label grows by about 32 px and squeezes the input
   mid-typing. Give the button `min-w-[5.75rem]` (fits "Stopping…") so the row never reflows during a stop.
6. **The composer height jumps at 375 px.** ChatPanel.tsx:565-568. "Check each citation before relying on it. Enter to
   queue." (about 350 px at 12 px) wraps to 2 lines in 343 px. "One question is waiting." is 1 line, so the sticky
   block shrinks by 16 px when a question is queued. Wrap "Enter to send/queue." in `max-sm:hidden` (Enter means nothing
   on touch), which keeps every state on one line.
7. **The failed state's under-input line is wrong.** ChatPanel.tsx:566-567. When `queued.failed`, the line says "One
   question is waiting." It isn't waiting. Show the default line instead. The chips are disabled (:526) but Ask is not,
   so the two paths disagree. After fix 2, enable the chips when the only queued item is the failed one, or disable both.
8. **The queued bubble can sit hidden under the composer.** ChatPanel.tsx:391. The auto-scroll effect ignores `queued`.
   During a tool phase (no tokens arriving), a newly queued bubble can end up behind the sticky block. Add `queued` to
   the deps.
9. **The text is duplicated when an auto-send fails.** ChatPanel.tsx:315. The queued text goes back into the input, but
   the local user bubble (`localId`) stays in the conversation. Remove it in this branch, as the busy branch does (:312).
10. **The bubble flickers on the 409/429 retry.** ChatPanel.tsx:312-313. The sent bubble reverts to a queued bubble for
    1 s and then sends again. This is acceptable, but keep the sent bubble and retry silently if that's cheap.
11. **"Stopped." reads like an answer.** It renders as `font-serif text-read` under "Answer" (:116). Render it as
    `text-meta text-ink-3`, matching the note paragraph style (:82), so a stop doesn't look like content.
12. **Disabled chips use `text-ink-4`.** ChatPanel.tsx:527. The spec (section 5) bans ink-4 for text. Match the disabled
    secondary Button (`bg-sunken text-ink-3`, Button.tsx:22).
13. **The empty chat doesn't focus the input.** Focus the input on load at `md+` only, so the phone keyboard doesn't open
    on its own.

## Widths (reasoned)
- 1440 / 1024: the column is capped at 720 px. All states fit on one row and the under-input line fits on one line.
  No issues beyond 5.
- 375: issues 4, 5 and 6. The chips scroll horizontally (`overflow-x-auto`), which is fine. The queued bubble is 85%
  wide and its actions wrap right-aligned, which is fine.

## Noted, not changed
The streaming status line (:477) is a second polite live region, left over from before. It announces tool labels as an
auto-sent question starts. It's acceptable, but it isn't the "one live region" the spec asks for.
