# Round 1 (delight): colour on "documents left to add"

## 1. Red for the count? No.
- Red already means two things here, the brand (`accent`) and "our failure" (`danger`, same hex as `accent-strong`). A red "4" reads as "4 things are broken", which goes against today's decision that these documents are not a fault.
- The task is optional. A red count of what's still left becomes a debt meter, and that's the guilt mechanic my school rules out. People come back because they can see progress, not because a number nags them.
- Colour should mark **change**, not what's still outstanding. The figure stays `text-ink` and keeps its weight through size (`font-serif text-title font-semibold`).

## 2. Where colour helps
Rule: green (`success`) shows up only when a document **becomes searchable**. Everything else stays ink.

| Element | Class | Why |
|---|---|---|
| "4 documents left to add" figure | `text-ink` | Neutral |
| Current step marker | `bg-ink text-canvas` (not `bg-accent`) | Shows position, not alarm |
| Step 1 "opened" bar | `bg-ink` on `bg-sunken`, `h-[3px]` | Opening a document isn't adding it, so it isn't a win yet |
| Done step marker | `CheckIcon text-success` | Earned |
| "+N" by the Coverage figure | `text-meta font-semibold text-success motion-safe:animate-fade-in`, 8 s | The win, shown in proportion |
| Count going 4 to 3 | `key={download}` + `motion-safe:animate-fade-in` (160 ms). Reduced motion: instant swap | The number moving is the feedback |
| Add result headline | `CheckIcon text-success` + text `text-ink` | Spec: text is ink only, and the icon carries the colour |

These stay neutral: the header dot (`bg-ink-3`), the ScopeRow rule (`border-line`), the "On the CRTC site" row count (plain `text-ink-2`, no Badge), and the gap segment of the coverage bar (`bg-sunken`, not `bg-warning`).

## 3. All done
- The count line is replaced, in place so nothing reshuffles, by `<CheckIcon className="text-success"/>` + `text-ui font-medium text-ink` "All 4 added. Every document on this case is searchable."
- At the same moment, the Coverage figure becomes "All 240" with a `text-success` check and "+4". The header dot turns `bg-success` "Complete".
- One 160 ms fade-in. No confetti and no sound. This is a regulatory tool, so the reward is a quiet "done", sized to the effort it took. On the next visit Coverage leads the panel, so the finished state is what she comes back to.

## 4. If the founder still wants red
Red would tell her something is broken and nag her about a task we've just called optional. If the count needs to stand out more, make it bigger, not red.
