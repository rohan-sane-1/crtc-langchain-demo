# Round 1 (craft): should "documents left to add" be red?

**Recommendation: no red. Keep the count in ink. Give success the only colour in this section, and let size, position and motion do the emphasis.**

## 1. Red for the count: no
- On this page red already means two things: the brand (`accent`) and "our failure" (`danger`, which is the same hex as `accent-strong`). A red "4" reads as an error. That undoes today's decision that these documents are not a fault.
- Spec rule: warning means "she can fix it" and danger means "our failure". This count is neither. It is an optional to-do, so the right register is neutral.
- A red number also outranks the Ask button and the danger Alert for add failures. When a real failure happens, it would no longer stand out.

## 2. Where colour goes (existing tokens only, no new hex)
| Element | Class |
|---|---|
| Figure "4" | `font-serif text-title font-semibold tabular-nums text-ink` |
| Heading icon | none while documents remain; `CheckIcon text-success` once resolved |
| Current step marker | `bg-ink text-canvas` |
| Done step marker | `CheckIcon size=14 text-success` |
| Step 1 progress bar | `h-[3px] bg-sunken` track, `bg-ink` fill, staying `bg-ink` at 100% (opening every document is not the goal; adding them is) |
| Open / Choose files | `secondary`, unchanged |
| Resolved line, "+N", add success | `text-success` |
| Add failure | the danger `Alert`, the only tint on the page |

Must stay neutral: the figure, the bar, the buttons, the current marker, and the intro and caption text. Success green is the only colour, and it appears only when something has actually been added.

## 3. Non-colour emphasis that works better
- **Size and position:** the serif figure is already the largest text in the section. Put it directly under the heading, above the intro.
- **Action weight:** the md full-width "Open next document · 2 of 4" button is what should draw the eye, more than the number.
- **Motion:** when an add lands, crossfade the figure from old to new over 160 ms with `motion-safe:animate-fade-in`, as the Coverage figure does. When it reaches 0, swap to "All missing documents are added." with a green check. Watching the number go down is the emphasis, and it is earned.
- **Copy:** "4 documents left to add" is fine. Do not add "missing!" or exclamation marks.

## 4. If the founder still prefers red
Red is our brand and our alarm, so a red count tells her something broke, when in fact we just decided nothing did. If she wants brand red here anyway, the least harmful place is the 20 px current-step marker (`bg-accent text-white`, 4.9:1), because it marks an action rather than a shortfall. Never use it on the number or the bar.
