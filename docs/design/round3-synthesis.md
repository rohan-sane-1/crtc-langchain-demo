# Round 3: synthesis (chief of staff)

Inputs: round1-{craft,editorial,delight}.md, round2-{craft,editorial,delight}.md, brief
`docs/product/kb-cleanup-brief.md`.

## Agreed by all three (not up for choice)
- **Scope row** as the first row inside the existing sticky composer card (not a banner, not
  dismissible): "Answers can see **12 of 1,558** documents ..." + "Get the missing documents".
  Visible on returning chats (ChatPanel scrolls to the bottom on open, so the top of the chat is
  off screen: editorial's finding).
- **Panel order when anything is fixable:** Get the missing documents (Step 1: case number +
  Copy + "Open CRTC public proceedings" -> the /18 list page in a new tab, confirmation line kept
  for the session; Step 2: Choose files / drop anywhere on the panel, full-panel drop overlay) ->
  Coverage (figure, per-reason rows closed by default, last synced) -> About this case. Complete
  case: Coverage first.
- **The count appears exactly twice:** scope row + panel figure. No banner, no tinted box, no
  dashed drop zone. Upload results report the change ("38 more documents are searchable", "+38").
- **Vocabulary:** sync, searchable, missing; four reasons (Download needed, Couldn't be read,
  Waiting to sync, Not supported).
- Related-ZIP and interventions links leave the main path.
- Case number: our `notice_number` comes from the CRTC public proceedings list itself, so it is
  what that page displays and searches. Question closed.

## Remaining disagreements (founder choice)
1. **How loud the scope row is when documents are missing.**
   - Editorial (recommended): one sentence with a 2 px left rule, amber when the user can fix it,
     red when it's our failure, hairline when complete; no icon, no fill. Calm and always present.
   - Craft: warning triangle icon + blunter copy "Answers search only 12 of 1,558 documents. The
     rest are missing." Most emphatic.
   - Delight: warning dot, a one-time rise-in (200 ms) and single pulse (600 ms) on first load.
2. **Header.**
   - Editorial (recommended): a bordered button with a state word (Incomplete / Complete /
     Syncing / Sync failed), no number. Glanceable on narrow screens where the panel is a drawer.
   - Delight: "Documents" button with a status dot.
   - Craft: no status in the header at all (bet that the scope row carries it).

## Recommendation
Editorial's direction as the base: the rule-and-sentence scope row and the state-word header,
plus delight's "+N" after an upload (already agreed). It meets "very clear" through permanence
and position rather than alarm styling, which fits the established restrained visual language.
**Real alternative:** craft's direction: more emphatic (icon + "The rest are missing"), no header
status. Choose it if the 5-second test is the overriding goal over calm.
