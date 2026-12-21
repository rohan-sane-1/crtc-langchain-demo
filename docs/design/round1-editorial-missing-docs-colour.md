# Round 1 (editorial): should "documents left to add" be red?

## 1. Red: no
Red already means two things here. It is the brand (`accent`), and the same hex (`#a81e15`) is `danger`, "our failure". A red "4" tells her something broke. Today we decided the opposite: these documents are not a fault and adding them is optional. A red count would undo that decision in one glance. It would also stay red for weeks on a 1,558-document case, so people learn to ignore red. Then the day a sync really fails, the red line about it gets ignored too.

## 2. Where colour may go
Colour should mark the finish, not the gap.
- **Success, only when something gets done:** the done-step check (`text-success`), the "+N" on the Coverage figure, and the final line "All 4 added." (`text-meta font-medium text-success` with `CheckIcon`).
- **Neutral, always:** the figure `font-serif font-semibold tabular-nums text-ink`; the current marker `bg-ink text-canvas`; the progress fill `bg-ink` on `bg-sunken`, 3 px; the heading with no icon while documents are outstanding; and every caption in `text-ink-2` or `text-ink-3`.
- **Never in this section:** `accent`, `warning`, `danger`. The one exception is the add-error Alert.

## 3. Hierarchy says it better than colour
The count isn't unclear because it is grey. It is unclear because it competes with two other numbers. "4 left to add", "2 of 4" and "3 left to open" all fight for the same idea. Keep one "left" number and make it big.
- **Figure** on its own line, `text-page` when this section comes first (the same rule as Coverage): **4**
- **Label** `text-ui text-ink-2`: "documents to add from the CRTC site". After the first add: "document left to add" / "documents left to add".
- **Button**: "Open document 2 of 4". The bar shows the same progress, so delete the line "3 left to open · 1 opened".
- **Under the button**, `text-caption text-ink-3`: "Next: {title} · {filer}". Once all are open: "All 4 opened. Now add the saved files below."
- **Done**: the figure line becomes "All 4 added." (success, as above).

That leaves one number she has to track, at the largest size in the panel. Weight and scale make it stand out without signalling danger.

## 4. If the founder still prefers red
Red is both our brand and our word for "broken". If we spend it on an optional to-do, people stop seeing it when something actually fails. If you want the count to pull harder, let's make it bigger, not redder.
