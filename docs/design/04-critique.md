# 04 - Critique of 03-plan (red team)

Author: designer-editorial. Date: 2026-11-26. Inputs: `03-plan.md`, `01-audit.md`, `02-research.md`, `frontend/app/chat/[id]/page.tsx`, `frontend/components/ChatPanel.tsx`, `frontend/components/KnowledgeBase.tsx`.
Method for contrast: I worked out every ratio by hand with the WCAG 2.x relative-luminance formula (sRGB linearisation, `(L1+0.05)/(L2+0.05)`). I had no shell, so nothing here was checked by running a tool; the numbers are arithmetic and I show the ones that disagree with the plan.

## What the plan gets right (better than I would have done alone)
- The requirement map (section 12) is complete and honest. Almost every audit item has a home, and the [FOUNDER] flags are in the right places.
- Moving the knowledge base out of the reading column and keeping it mounted is the single biggest improvement. It fixes the hierarchy collapse in audit B7.
- Restraint list (section 13) is right: no gradients, glass, emoji or sparkle, two shadows, no uppercase eyebrows.
- The streaming draft in ink with the final answer replacing it in place is correct craft.
- Sources row under each answer, and comparing the selected citation by object identity, are both well reasoned.
- Error copy is kept verbatim. Good.

My bias as the editorial designer: I care more about type and voice than the plan does. I have tried to separate "this is a bug" from "this is my taste". Taste items are marked as suggestions.

---

## (a) Verdicts

| Quality | Verdict | Why |
|---|---|---|
| Clear | **Mostly yes, with two gaps.** | The conversation is the focus and the primary flow is short. But below 1280 px the proceeding you are asking about and its "Incomplete" warning disappear into a drawer. The chat header shows the chat title, which is often "New chat", instead of the proceeding. For a tool that answers from one proceeding's record, the reader must always see which record and whether it is complete. |
| Professional | **Yes, once the token and a11y bugs are fixed.** | Tokens, states and roles are thorough. Bugs below: a `:focus-visible` rule that reshapes elements, a wrong brand-red contrast figure, a factual overclaim in the composer note, and duplicate-markup risks. |
| Premium | **Not yet. It will look competent, not premium.** | Inter, a warm grey ramp, 6/8/12 radii, a red primary button and a left rail is the default output of every shadcn/v0 build in 2026. Take the logo away and nothing identifies this product. Premium here should come from document-grade typography for the evidence (answers and passages), not from more chrome. See M1. |

---

## (b) Vibecoded tells, found or at risk

1. **Inter as the only face** (section 1.1). It is the default of the generated-UI ecosystem. With the logo removed, this cannot be told apart from any other AI chat app. Fix: M1.
2. **Two near-identical reds plus a third in the logo.** `brand #DA291C` (nav bar, passage rule, placeholder logo) sits beside `red-600 #C8241A` (buttons, focus) in the same viewport. The founder measured the logo at about #EE2722. That is three reds within 15% of each other, which reads as token drift. Fix: M3.
3. **Red used for focus and for the focused composer.** The composer is focused most of the time anyone is on the chat page. A red border plus a red ring on a text field reads as a validation error in every enterprise system, and Rogers staff live in those systems. Fix: M3.
4. **Red evidence rule** (6.5 Passage, 2 px brand-red left border). In legal and regulatory documents red marks redlines, deletions and disputes. The passage is the most trustworthy thing on screen, and marking it red signals the opposite. Fix: use a 2 px `ink` rule.
5. **Cases "Select" turns red on row hover/focus-within** (8.4). A red button that follows the mouse down the table is decoration, not function. It is also a non-standard affordance: the control changes rank as the pointer passes. Fix: always secondary.
6. **The "1-2-3 numbered circles" onboarding** (5, first run). Numbered steps in tinted circles under a headline is the most recognisable generated empty state there is. The plan's own section 13 bans hero decoration, and this is the same thing in another form. Fix: S2.
7. **Five text sizes between 11 and 15 px** (11 pill, 12, 13, 14, 15). The steps are 1 px apart, so hierarchy falls to weight 600 alone. That flat, everything-medium look is a common generated-app tell. Answer body at 15 px against 14 px UI is not a perceptible difference. Fix: S1.
8. **Rules the plan breaks itself.** `text-[11px]` on pills breaks "Text minimum 12 px" (section 10). `rounded-full` on the coverage meter and on the step circles breaks "rounded-full only for citation pills, avatar initial, status dot" (section 1.2). Two disabled treatments exist (`bg-sunken text-ink-4` vs "ink-4, no underline"). Inconsistencies like these are what make a build look assembled rather than designed.
9. **Box soup coming back in the knowledge base** (7). In the complete state the panel shows a success Badge "Complete", a success Alert "Every document on the public record is searchable.", a coverage meter, green status dots and a success-dot group. That is five green signals for one fact. Fix: M5.
10. **The coverage meter** (7.3) is decoration without function. It is `aria-hidden` because the text already says the same thing. Its "pending" (`ink-4` #A19D96) and "skipped" (`line-strong` #8F8B84) segments are visually indistinguishable at 1.15:1. Cut it.
11. **Composer stack**: 1 px `line-strong` border, `shadow-raised`, a 24 px white fade, a red focus border, a red ring and a red send button. Six treatments on one control. Keep the border and the fade; drop the shadow on the composer (keep it for the login card only).
12. **User bubble with one sharp corner** (radius-lg with radius-sm bottom-right). That is the iMessage/ChatGPT tail cliché. Use a uniform `radius-md` (8 px).

---

## (c) Audit requirements missing or compromised

1. **A3 case card: compromised below xl.** At 1024 to 1279 px (a 1920 px laptop at 150% scaling lands at 1280; 1366 px at 125% lands at 1093), the notice number and title live only in the drawer. Required: show the notice number and title in the chat header at every width (M2).
2. **A6 record state: compromised below xl.** "This knowledge base is incomplete…" is the trust signal for every answer, and below 1280 px it is hidden behind a "Documents" button. Fix without changing props: give the page header an empty slot (`<div id="kb-status-slot">`). KnowledgeBase then portals its status Badge into the slot with `createPortal`. This is internal to KnowledgeBase, so its exported props are unchanged. The "Documents" button sits next to it (M2).
3. **A6 upload label text is changed.** "Upload ZIP or files" becomes "2. Upload ZIP or files" (7.7). That alters the accessible name of the file input, and `getByLabelText("Upload ZIP or files")` exact-match tests will fail. Keep the step number in a separate `aria-hidden` span outside the `<label>`. The same applies to step 1's link text.
4. **A5 "Source [c3]" becomes "Source 3"**: an existing string changes. I agree with the change, but it must be listed in section 11 and the QA note, not only in 6.5.
5. **A7 table and mobile card list (8.4) duplicate every Select button.** jsdom does not apply Tailwind's `hidden`, so `getByRole("button", {name: "Select proceeding 2026-259"})` will find two matches and the step-6 tests will break. Recommendation to the founder: keep the table with horizontal scroll below md for v1 (it is already `min-w-56rem` + `overflow-x-auto`). Revisit cards later.
6. **A2 one primary per view is broken on home first run.** The header has a primary "New chat" and the empty state has a primary "Browse proceedings". When there are 0 chats, hide the header actions (the empty state carries them). Otherwise demote "New chat" in the header to secondary.
7. **A4 "nothing tells you Enter sends"** (audit B8) is not addressed. Add the hint to the composer note (see M4 copy).

---

## (d) Under-specified for an engineer

1. **Scroll model.** It is not stated which element scrolls (window, `<main>`, or the conversation column). That choice decides whether the sticky header, the sticky composer, `scrollIntoView` and the fixed source panel all work. Specify: `body` does not scroll; the shell is `h-dvh grid`; `<main>` is `overflow-y-auto` and owns the page header (`sticky top-0`) and the composer (`sticky bottom-0`); the context column is a sibling with its own `overflow-y-auto`. Set `scroll-padding-top: 56px; scroll-padding-bottom: 140px` on `<main>` so keyboard focus is never hidden under the sticky bars (WCAG 2.4.11).
2. **Context column vs page header.** It is not stated whether the 360 px column starts below the 56 px header or runs full height. If full height, give it its own 56 px header row ("Case") so the rules align. The source panel's `top 0` then covers that row, which is correct.
3. **One KnowledgeBase element across breakpoints.** "Render it inside the drawer element" can still be built as two trees. Specify one `<aside>`: `fixed inset-y-0 right-0 w-[400px] translate-x-full xl:static xl:translate-x-0`. Below xl it carries `inert` when closed, so off-screen links and buttons are not focusable.
4. **Z-order.** Three overlays can stack: the nav drawer, the context drawer and the source drawer. Specify z-index tokens (scrim 40, drawers 50, source 60) and the rule that only one drawer is open at a time below xl. Opening the source panel closes the context drawer.
5. **Presets row.** The four presets come to about 800 px at text-sm with padding, which is wider than the 720 px column. "Horizontal scroll, no visible scrollbar" leaves desktop mouse users unable to reach the last chip. Specify `flex-wrap` at sm and up, and horizontal scroll only below sm.
6. **New chat with a case and no messages.** The auto-run "open" turn is the user's first impression, and the plan never describes that screen. Specify: label "Copilot" + status line "Checking knowledge base…", with the presets visible and disabled.
7. **Rail "Recent".** The plan does not say how the active chat is shown (use the same row treatment as active nav, with `aria-current="page"`) or when the list refreshes (on route change; titles may change after the first turn). It must also not fetch `/chats` before `useRequireUser` resolves, or every protected load fires a 401.
8. **`aria-current="page"`** on active nav rows is not specified at all.
9. **Checkbox spec contradicts itself.** "16 px, line-strong border" and `accent-color` cannot both apply to a native checkbox. Use native + `accent-color` only.
10. **Missing icons.** "Back to chat" and pagination "Previous" need `chevron-left`, which is not in the icon list. Add `chevron-left`; drop `panel-right` if "Documents" uses `file`.
11. **Date-only values** (deadline, posted). `new Date("2026-12-01")` parses as UTC midnight, so "Closes today" and the displayed date are off by one in Toronto every evening. Parse `YYYY-MM-DD` into a local date before formatting or doing date arithmetic.
12. **Redefining `--text-base` to 14 px** silently changes every unmigrated `text-base` class. Note it in the build order: step 1 changes the size of untouched screens.
13. **Disabled feedback buttons.** The look of the non-selected button after rating is not specified. Use `text-ink-4` with no background.

---

## (e) Accessibility and contrast (my computed values)

| Pair | Plan says | I get | Note |
|---|---|---|---|
| ink #1C1B19 / white | 17.2 | 17.21 | ok |
| ink / sunken #F7F6F4 | 16.0 | 15.94 | ok |
| ink-2 #57544F / white | 7.5 | 7.54 | ok |
| ink-2 / sunken | 7.0 | 6.98 | ok |
| ink-3 #6E6A64 / white | 5.4 | 5.37 | ok |
| ink-3 / sunken | 5.0 | 4.97 | passes; see hover row |
| ink-3 / sunken + 5% hover tint | not given | ~4.51 | **barely passes; ink-3 on sunken + `pressed` (9%) is ~4.15, which fails.** Rail text must be ink-2, never ink-3. |
| ink-4 #A19D96 / white | 2.7 | 2.70 | only for disabled or decorative use |
| line-strong #8F8B84 / white | 3.4 | 3.39 | ok (1.4.11); on sunken 3.14, ok |
| white / red-600 #C8241A | 5.6 | 5.64 | ok |
| white / red-700 #A81E15 | 7.3 | 7.34 | ok |
| **white / brand #DA291C** | **4.45 (fails)** | **4.87 (passes AA)** | **The plan's figure is wrong.** #DA291C passes AA for normal text on white. That removes the reason for a separate red-600. |
| white / #EE2722 (founder's logo reading) | not given | 4.24 | fails for text, so it must not become the UI red |
| red-700 / red-50 #FDF1F0 | 6.7 | 6.65 | ok |
| success #1E6B3A / #EEF7F1 | 6.0 | 5.97 | ok |
| warning #8A5A00 / #FDF6E7 | 5.5 | 5.51 | ok; on white 5.93 |
| disabled send: ink-4 / sunken | not given | 2.50 | exempt, but the most common composer state is a near-invisible square. Use ink-3 on sunken for the disabled icon (4.97). |
| user bubble sunken / white | not given | 1.08 | non-text, exempt, but the bubble edge vanishes on office monitors. Use #F1EFEC (S4). |

Other a11y defects:
- **`:focus-visible { border-radius: 4px }` is a bug.** It changes the element's own corner radius on focus: pills, the composer and chips will visibly reshape when tabbed to. Outlines already follow `border-radius`. Delete that declaration.
- **The focus ring is invisible against the primary button.** A red ring offset 2 px from a red button reads as a slightly bigger button. Use the ink ring in M3.
- **Hidden-scrollbar presets** (d5) are unreachable by mouse.
- **Off-screen drawers** need `inert` when closed (d3).
- The **11 px citation number** is inline, so it is exempt from target size (2.5.8 inline exception), but it breaks the 12 px floor. Use 12 px with a `h-[18px]` pill.
- The existing streaming `aria-live="polite"` region now wraps the draft, so screen readers announce every token. Behaviour is unchanged, but put `aria-live` on the status line only and give the draft `aria-hidden` until final. This needs founder approval because it changes what is announced.

---

## (f) Prioritised changes

### Must-fix

**M1. Give the evidence a typeface (premium, recognisability).** Replace Inter with an open, licence-free pair, both on Google Fonts via `next/font`:
- UI: **Source Sans 3** (400/500/600, Latin Extended, `tnum`), `--font-sans`.
- Reading: **Source Serif 4** (400/600, optical sizes), `--font-serif`. Used **only** for assistant answer body and headings, the source panel document title and Passage, and the empty-state headline. Answer body: serif 16/26 (`--text-read: 1rem; line-height 1.625rem`).

This is the move that makes the product look like a document tool from a regulator's desk rather than a chatbot. Answers read like a brief, and the UI stays a quiet sans. It still respects "one accent" and adds no dependency. If the founder rejects a serif, the fallback is Source Sans 3 alone; it is still less generic than Inter.

**M2. The proceeding and its completeness are always visible.** The chat header gets two lines at every width:
- Line 1: the notice number in text-sm 500 ink-2 tabular-nums, then " · " and the case title in text-base 600 ink, truncated, with the full title in `title`. Example: "2026-259 · Call for comments on wholesale fibre access".
- Line 2: none. Move the chat title to the rail "Recent" list and the document `<title>`.
- Right side: the KB status Badge, portalled from KnowledgeBase into `#kb-status-slot` (c2). Then, below xl, the "Documents" button. "Incomplete" therefore never hides behind a click.

**M3. One UI red, used for action only. Ink for focus.**
- Tokens: `--color-accent: #DA291C` (4.87:1 on white; button fill, active nav bar, selected pill text, checkbox) and `--color-accent-strong: #A81E15` (hover, pressed, danger text). Delete `red-600` and `brand`. The logo SVG keeps its own colours.
- Focus: `outline: 2px solid var(--color-ink); outline-offset: 2px;` with no border-radius line. Ink on white is 17:1, and the ring stays visible on red buttons.
- Composer focus-within: `border-ink-2`, no red.
- Passage rule: `ink`, not red. Cases Select: always secondary, with no red on hover.
- The rail active bar stays red. Primary buttons and the send button stay red.

**M4. Copy that does not overclaim.** "Answers come only from this proceeding's synced documents." is contradicted by the product's own `citation_valid === false` warning. Replace with:
- Composer note: **"Copilot searches this proceeding's synced documents. Check each citation before relying on it. Enter to send."**
- Login subtitle (less brochure): **"Answers about CRTC proceedings, cited to the documents on the public record."**
- First-run step "Copilot syncs its documents": confirm the open turn actually starts a sync. If it only checks, write "Copilot checks which documents are searchable".

**M5. Cut redundancy and fix the self-contradicting tokens.**
- Delete the coverage meter (7.3).
- In the complete state, show the Badge plus the existing sentence as plain text-sm ink-2, not a success Alert. Keep Alerts for states that need action: error, listing_failed, warnings, incomplete, upload_failed.
- Delete the `:focus-visible` border-radius.
- Pills use `text-xs` (12 px).
- Allow `rounded-full` only for pills, the avatar and dots.
- Hide the header actions on home when there are 0 chats.
- Keep the step numbers outside `<label>` text (c3).
- Keep the cases table below md; no duplicate card list (c5).

### Suggestions

- **S1. Type scale.** Collapse the sizes to 12 / 13 / 14 / 16 (serif read) / 18 / 22 / 28, and remove `text-md`. If you keep 14 px as UI base, rename the token `--text-ui` so that `text-base` keeps Tailwind's meaning during migration.
- **S2. First run without the 1-2-3 circles.** Headline (serif 28): **"Ask the public record."** Body: **"Choose a CRTC proceeding. Copilot reads what was filed and answers with numbered citations to the exact passage."** One primary, "Browse proceedings", and a ghost "Start a blank chat". Nothing else.
- **S3. Answer label.** "Copilot" on every answer will be confused with Microsoft 365 Copilot, which Rogers staff very likely also use. Founder question: rename the answer label to **"Answer"** and consider the product name. My recommendation is to keep "Proceeding Copilot" as the product name and use "Answer" as the per-message label.
- **S4. User bubble.** Use `#F1EFEC`, uniform radius-md (8 px), and text-base sans. The question stays visually subordinate to the serif answer.
- **S5. Disabled send** shows an ink-3 icon on sunken, not ink-4.
- **S6. Composer shadow.** Remove it; the white fade plus border is enough.
- **S7. Rail.** Chat titles in ink-2, with the active title in ink 500. Never ink-3 on rail hover or pressed.
- **S8. Notice numbers.** With M1, set them in Source Sans 3 `tnum` 500. They are the identifiers regulatory staff scan for, so give them a consistent style everywhere: case header, table and case card.

## Decisions needed from the founder (not decided here)
1. Serif for answers and evidence (M1). Recommended: yes.
2. Answer label "Answer" vs "Copilot" (S3).
3. Live-region change for streaming draft (e, last bullet).
4. Mobile cases: horizontal-scroll table for v1 rather than duplicate cards (c5). Recommended: table.
