# 03 - Redesign plan: CRTC Proceeding Copilot (Rogers)

Author: designer-craft. Date: 2026-11-26. Inputs: `01-audit.md`, `02-research.md`.
Constraint: presentation only. No API, SSE, `lib/` or exported-prop changes. Items that touch behaviour, however lightly, are marked **[FOUNDER]** with a recommendation.

## 0. Core idea (two sentences)
A quiet, document-grade workspace: warm neutral surfaces, one typeface, and Rogers red used only where it means "this is Rogers" or "this is the next thing to do". The conversation is the centre of every chat screen; the case, its documents and any cited source live in a right-hand context column that never hides the answer you are reading.

Primary flow (steps to a cited answer): 1 Sign in -> 2 New chat -> 3 Choose a proceeding -> 4 Read the opening summary / press a suggested question -> 5 Click a [n] pill to verify. Today the same flow also requires scrolling past the documents panel at step 4; the redesign removes that.

---

## 1. Tokens (Tailwind 4, `app/globals.css`)

### 1.1 Font (one family)
**Inter** (variable) via `next/font/google`. Reasons: designed for 12-16 px UI text, tabular figures for dates/notice numbers, full Latin Extended for French filing titles, used by Notion (research). It is not the brand face (Rogers appears to use the proprietary TedNext, not verified); Inter sits neutrally beside the wordmark. Notice numbers drop `font-mono` and use Inter with `tabular-nums` so the app stays one family.

`app/layout.tsx`:
```tsx
import { Inter } from "next/font/google";
const inter = Inter({ subsets: ["latin", "latin-ext"], variable: "--font-inter", display: "swap" });
// <html lang="en" className={inter.variable}>
// <body className="bg-canvas font-sans text-ink antialiased">
```

### 1.2 `@theme` block
```css
@import "tailwindcss";

@theme inline {
  --font-sans: var(--font-inter), ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif;
}

@theme {
  /* Brand red (Pantone 485 C, #DA291C, sourced in 02-research) */
  --color-brand: #DA291C;          /* logo, marks, active indicators. Not for small text. */
  --color-red-600: #C8241A;        /* primary button fill, red text links */
  --color-red-700: #A81E15;        /* primary hover/pressed, danger text */
  --color-red-50:  #FDF1F0;        /* selected citation, danger alert background */
  --color-red-100: #F9DEDB;        /* selected pill border, danger alert border */

  /* Warm neutrals ("ink" = text, "line" = borders, surfaces) */
  --color-ink:      #1C1B19;       /* primary text, headings */
  --color-ink-2:    #57544F;       /* secondary text, labels */
  --color-ink-3:    #6E6A64;       /* meta, placeholders, captions (min for any text) */
  --color-ink-4:    #A19D96;       /* disabled text, decorative icons only */
  --color-line:     #E7E5E1;       /* dividers, card borders */
  --color-line-strong: #8F8B84;    /* input borders, checkbox borders (3:1 component contrast) */
  --color-canvas:   #FFFFFF;       /* main content */
  --color-sunken:   #F7F6F4;       /* rail, page behind cards, table header, code-ish areas */
  --color-hover:    rgb(28 27 25 / 0.05);  /* row/ghost hover tint */
  --color-pressed:  rgb(28 27 25 / 0.09);

  /* Status (text on tint) */
  --color-success:    #1E6B3A;  --color-success-bg: #EEF7F1;  --color-success-line: #CFE7D8;
  --color-warning:    #8A5A00;  --color-warning-bg: #FDF6E7;  --color-warning-line: #F1DDAE;
  --color-danger:     #A81E15;  --color-danger-bg:  #FDF1F0;  --color-danger-line:  #F9DEDB;

  /* Type scale: size / line-height */
  --text-xs: 0.75rem;     --text-xs--line-height: 1rem;        /* 12/16 badges, captions */
  --text-sm: 0.8125rem;   --text-sm--line-height: 1.25rem;     /* 13/20 meta, tables, labels */
  --text-base: 0.875rem;  --text-base--line-height: 1.375rem;  /* 14/22 UI default */
  --text-md: 0.9375rem;   --text-md--line-height: 1.5rem;      /* 15/24 answer body, user messages */
  --text-lg: 1.125rem;    --text-lg--line-height: 1.625rem;    /* 18/26 section, drawer titles */
  --text-xl: 1.375rem;    --text-xl--line-height: 1.75rem;     /* 22/28 page titles */
  --text-2xl: 1.75rem;    --text-2xl--line-height: 2.125rem;   /* 28/34 login, empty-state headline */
  /* Weights used: 400 body, 500 labels/buttons, 600 headings. Nothing else. */
  /* Headings >= text-xl: tracking -0.01em. */

  /* Radii: restrained */
  --radius-sm: 6px;    /* buttons, inputs, selects, badges */
  --radius-md: 8px;    /* cards, menus, table container, alerts */
  --radius-lg: 12px;   /* composer, drawers' inner cards, login card */
  /* rounded-full only for: citation pills, avatar initial, status dot. */

  /* Shadows: two, both faint */
  --shadow-raised: 0 1px 2px rgb(28 27 25 / 0.06), 0 1px 1px rgb(28 27 25 / 0.04);   /* composer, login card */
  --shadow-overlay: 0 8px 24px rgb(28 27 25 / 0.12), 0 2px 6px rgb(28 27 25 / 0.06);  /* drawers on < xl, menus */

  /* Motion */
  --ease-standard: cubic-bezier(0.2, 0, 0, 1);
  --duration-fast: 120ms;   /* hover, press, colour */
  --duration-base: 160ms;   /* drawers, disclosures, fades */
  --duration-slow: 200ms;   /* max anywhere */
}

/* Spacing: Tailwind 4 default --spacing: 0.25rem (4 px). Use only even steps for layout
   (2, 3, 4, 6, 8, 10, 12, 16 = 8, 12, 16, 24, 32, 40, 48, 64 px); 1 (4 px) only inside components. */

@layer base {
  :focus-visible { outline: 2px solid var(--color-red-600); outline-offset: 2px; border-radius: 4px; }
  ::selection { background: var(--color-red-100); }
  @media (prefers-reduced-motion: reduce) {
    *, *::before, *::after { animation-duration: 0.01ms !important; animation-iteration-count: 1 !important;
      transition-duration: 0.01ms !important; scroll-behavior: auto !important; }
  }
}
```
Do **not** add `--color-*: initial` during the build (breaks unmigrated classes). Add it as the last build step so stray `neutral-*`/`blue-*` classes fail loudly in review.

### 1.3 Contrast (WCAG 2.2, computed with the relative-luminance formula)
| Foreground / background | Ratio | Use | Verdict |
|---|---|---|---|
| ink #1C1B19 / white | 17.2:1 | body | AAA |
| ink / sunken #F7F6F4 | 16.0:1 | rail text | AAA |
| ink-2 #57544F / white | 7.5:1 | labels | AAA |
| ink-2 / sunken | 7.0:1 | rail secondary | AAA |
| ink-3 #6E6A64 / white | 5.4:1 | meta, placeholder | AA |
| ink-3 / sunken | 5.0:1 | rail meta | AA |
| ink-4 #A19D96 / white | 2.7:1 | disabled, decorative icons only | n/a (exempt) |
| line-strong #8F8B84 / white | 3.4:1 | input borders | AA non-text (1.4.11) |
| white / red-600 #C8241A | 5.6:1 | primary button | AA |
| white / red-700 #A81E15 | 7.3:1 | primary hover | AAA |
| **white / brand #DA291C** | **4.45:1** | **fails AA for normal text** | brand red is never a text background or text colour at < 18.66 px bold; it is for the logo and non-text marks (>= 3:1 is met) |
| red-700 / red-50 | 6.7:1 | selected pill, danger alert | AA |
| success #1E6B3A / success-bg | 6.0:1 | complete badge | AA |
| warning #8A5A00 / warning-bg | 5.5:1 | incomplete, closing soon | AA |
| red-600 focus ring / white | 5.6:1 | focus indicator | meets 2.4.11 |

### 1.4 Icons
No icon library, no emoji. One file `components/ui/icons.tsx` with inline 16 px / 20 px SVGs, 1.5 px stroke, `currentColor`, `aria-hidden`: plus, search, arrow-up (send), chevron-down, chevron-right, x (close), external-link, thumb-up, thumb-down, upload, refresh, file, check-circle, alert-triangle, alert-circle, menu, log-out, panel-right. Icon buttons always carry `aria-label`.

---

## 2. Primitives (new files in `components/ui/`, presentational only)

| Component | Spec |
|---|---|
| `Button` variant `primary` | red-600 fill, white text, 500 weight, text-base, h-9 (36 px), px-4, radius-sm. Hover red-700, pressed red-700 + inset `--color-pressed`. Disabled: `bg-sunken text-ink-4`, no opacity trick. **Max one primary per view.** |
| `Button` variant `secondary` | white fill, 1 px line-strong border, ink text. Hover bg-hover. |
| `Button` variant `ghost` | no border, ink-2 text, hover bg-hover. Used in rail, toolbars, "Clear filters". |
| size `sm` | h-8 (32 px), px-3, text-sm. Table "Select", KB actions. |
| `IconButton` | 32x32 (36 on touch < md), radius-sm, ghost styling, required `aria-label`. |
| `Input`/`Select` | h-9, radius-sm, 1 px line-strong, white, text-base, placeholder ink-3. Focus: border red-600 + focus ring. Select uses native `<select>` with custom chevron via `appearance-none` + background SVG. Date inputs native. |
| `Label` | text-sm, 500, ink-2, mb-1.5. |
| `Badge` | h-5, px-2, radius-sm, text-xs 500. Tones: neutral (sunken/ink-2), success, warning, danger. Optional 6 px leading dot. |
| `Alert` | radius-md, 1 px tone line, tone bg, 12 px padding, 16 px icon left, title (500) + body (text-sm). Tones: warning, danger, success, neutral. `role` passed through unchanged from the current element (alert/status). |
| `Skeleton` | `bg-sunken` block, radius-sm, shimmer = opacity pulse 0.6 -> 1, 1.2 s; reduced motion: static. |
| `Spinner` | 14 px ring, ink-3, 700 ms rotate; reduced motion: static dot. |
| `Card` | white, 1 px line, radius-md. No shadow. |

---

## 3. App shell

```
>= lg (1024)                                                       >= xl (1280) on chat pages
+-------------+--------------------------------------------------+-----------------+
| RAIL 256px  |  MAIN (canvas white)                             | CONTEXT 360px   |
| bg-sunken   |  page header 56px (sticky, border-b line)        | bg-white        |
| border-r    |  content                                         | border-l line   |
+-------------+--------------------------------------------------+-----------------+
```

**Rail** (new `components/AppShell.tsx`; wraps `/`, `/chat/[id]`, `/cases`; not `/login`):
- Top, 56 px: logo slot (see 3.1), then 1 px vertical divider, then "Proceeding Copilot" text-base 600 ink. Links to `/`.
- `New chat` button: secondary, full width, plus icon. (Red is saved for the action inside the page.) Calls the same `POST /chats` + push used on home.
- Nav (ghost rows, h-8, radius-sm, 12 px icon gap): "Chats" (`/`), "Proceedings" (`/cases`). Active row: bg-white, ink text, 2 px brand-red bar on the left inside the row (the only red in the rail).
- **[FOUNDER] Recent chats section**: label "Recent" (text-xs, 500, ink-3, uppercase not used) and up to 20 chat titles, single line, truncate, full title in `title` attribute. This reuses the existing `GET /chats` on every shell page (a new read call from new places, no API change). Recommendation: yes; it is what makes the app feel like ChatGPT/Notion. Fallback if no: rail shows only nav.
- Bottom: user row: 24 px initial circle (sunken, ink-2, from email), email truncated text-sm ink-2, `IconButton` log-out (aria-label "Log out") calling the existing logout.
- < lg: rail hidden; a 56 px top bar shows menu `IconButton` (aria-label "Open navigation"), logo, product name. Menu opens the rail as a left drawer (shadow-overlay, scrim `rgb(28 27 25 / 0.32)`, 160 ms slide, Escape closes, focus returns to the menu button).

**Page header** (56 px, sticky, white, border-b line, px-6): title text-lg 600 left; actions right.

### 3.1 Logo slot and fallback
- Component `components/ui/BrandLogo.tsx`: `<img src="/brand/rogers-logo.svg" alt="Rogers" height={20}>`, width auto. 20 px tall in rail and top bar, 28 px on login. Never recolour, never place on red, min 8 px clear space each side.
- File path is pending (STATE.md). Until it exists, render a **text placeholder**, not a drawn pinwheel: inline SVG `<text>` "Rogers" in Inter 600, fill brand, same height, `aria-label="Rogers"`. Imitating the trademarked pinwheel is deliberately avoided; the real file replaces the placeholder by dropping it at `frontend/public/brand/rogers-logo.svg`.
- Favicon: out of scope until the founder supplies the mark.

---

## 4. Login (`/login`)
- Page bg sunken. Centered card 400 px wide (full width minus 32 px on mobile), white, radius-lg, shadow-raised, padding 40 px (24 on mobile).
- Stack (left-aligned, 16 px gaps): BrandLogo 28 px; title "Proceeding Copilot" text-2xl 600 tracking -0.01em; subtitle text-md ink-2 "Ask questions about CRTC proceedings and get answers cited to the public record."; 8 px; Google button container (`GoogleLogin` with props `theme="outline" size="large" shape="rectangular" text="signin_with" width="320"`; these are documented visual props only); error `Alert` danger (existing copy unchanged).
- Footer under card, text-xs ink-3, centered: "For Rogers regulatory teams. Answers can be wrong; always check the cited source."
- **[FOUNDER]** confirm audience line and whether to say "Rogers Google account".

---

## 5. Home / Chats (`/`)
Header: "Chats". Right: secondary "Browse proceedings", primary "New chat".

Content max-w 880 px, px-6 py-8.
- **List**: Card containing rows (h-14, px-4, divider line). Row: title text-base 500 ink (truncate) left; right: updated date text-sm ink-3 tabular-nums. Hover bg-hover, whole row is the existing Link. Date format: `Intl.DateTimeFormat("en-CA", { month: "short", day: "numeric" })` for this year, add year otherwise; full timestamp in `title`. (Replaces noisy `toLocaleString()`.)
- **Loading**: 5 skeleton rows (title bar 40% width, date bar 64 px).
- **First run (0 chats)**: no card. Centered in content, max-w 480:
  - Headline text-2xl 600: "Ask the public record"
  - Body text-md ink-2: "Pick a CRTC proceeding. Copilot reads the documents filed on it, then answers your questions with numbered citations you can check."
  - Three numbered steps, text-sm, ink-2, numerals in a 20 px sunken circle: "1 Choose a proceeding" / "2 Copilot syncs its documents" / "3 Ask, and verify each citation"
  - Buttons: primary "Browse proceedings" (`/cases`, which creates the chat on select), secondary "New blank chat".
- Error (behaviour gap, audit C): not shown today. **[FOUNDER]** allow a 1-line catch in home to render `Alert` danger "Could not load your chats. Reload the page to try again." Recommended.

---

## 6. Chat page (`/chat/[id]`)

### 6.1 Layout
- Page header: left: chat title text-lg 600 (truncate). Under it nothing (Thread id moved, see 6.7). Right (< xl only): `Button` ghost sm "Documents" with panel-right icon, opens context drawer.
- Main: conversation column `max-w-[720px] mx-auto px-6`, scroll area fills height; composer sticky at the bottom of the column with a 24 px white fade above it (solid white gradient to transparent, 24 px; the only gradient in the app and it is functional).
- Context column (>= xl, 360 px, white, border-l, own scroll): **Case card** then **Documents** (KnowledgeBase). When a citation is open, the Source panel occupies this column on top (see 6.5).
- < xl: context column becomes a right drawer (400 px, full width < sm) opened by "Documents". **KnowledgeBase must stay mounted while the drawer is closed** (render it inside the drawer element and hide with `hidden`/translate, never unmount) so its 2 s polling and state behave exactly as today.

### 6.2 States
- User loading: shell renders with skeletons (header title bar 200 px; three message skeletons), not a blank page. (Shell can render before user resolves; page body still waits on user, as today.)
- Not found: centered empty state: "Chat not found" (text-xl 600), "It may have been deleted, or the link is wrong." text-md ink-2, secondary button "Back to chats".
- **No case attached** (first-run for a chat): centered in column, max-w 440: file icon in 40 px sunken square (radius-md); "Which proceeding is this chat about?" text-xl 600; "Copilot answers from one proceeding's public record at a time. You can't change it later." text-md ink-2; primary "Choose a proceeding" -> `/cases?chat={id}` (same href as today). No composer (unchanged behaviour).
- Case attached, case summary loading: case card skeleton; conversation shows message skeletons.

### 6.3 Case card (context column, top)
Padding 20 px, border-b line. Overline: notice number text-sm 500 ink-2 tabular-nums (plain text). Title text-base 500 ink, line-clamp-3, full text available on expand (`title` attr). Source link if `safeHref(source_url)`: ghost sm "View on CRTC site" with external icon. All upstream text stays as React text nodes.

### 6.4 Conversation (ChatPanel)
- Vertical rhythm: 32 px between turns.
- **User message**: right-aligned, max-w 85%, bg sunken, ink text, text-md, radius-lg with radius-sm on the bottom-right corner, px-4 py-3, `whitespace-pre-wrap`. (Black bubbles removed: heavy and ink-on-white reads as the primary voice; the answer should be the primary voice.)
- **Assistant answer**: no bubble, no border. Full column width. Label row above: plain text "Copilot" text-sm 600 ink (no avatar, no logo badge). Paragraph styles:
  - `heading`: text-base 600 ink, mt-6 (mt-0 if first).
  - `body`: text-md ink, mt-3, max line length governed by 720 px column (~80 ch).
  - `note`: text-sm ink-3, mt-3, no italic, 2 px `line` border-left, pl-3. No copy change.
- `citation_valid === false`: `Alert` warning at top of the answer, same text and `role="alert"`. Title "Check before relying on this", body = existing sentence.
- **Sources row** (additive, derived from the answer's paragraphs, no new data): under the answer, "Sources" text-sm 500 ink-2 followed by up to 6 compact chips "1 Rogers Comm…" (number + truncated `doc_title`, 160 px max), "+N" if more. Clicking a chip calls the same `onCite`. This fixes the ChatGPT gap: the source list is visible without hunting.
- **Feedback row** (only when `run_id`): right of Sources row, or below on mobile: text-sm ink-3 "Was this helpful?" then two `IconButton`s (thumb-up "Helpful", thumb-down "Not helpful"). Selected: ink icon, bg sunken, `aria-pressed="true"`; after rating both disabled (as today); copy unchanged. No emoji.
- Plain assistant `content` (no structured): same body style.

### 6.5 Citations
**Inline pill** (replaces blue chip):
- Inline-flex, h-[18px], min-w-[18px], px-1, rounded-full, text-[11px] 600 tabular-nums, bg sunken, ink-2, 1 px line border, `vertical-align: 1px`, mx-0.5. Label is the number (as today).
- Hover: bg-hover, ink. Focus-visible: standard ring.
- **Selected** (its citation object is the open one; compare by object identity, not id, because ids repeat across answers): bg red-50, border red-100, text red-700. Internal-only prop on the non-exported `Paragraph`; exported props unchanged.
- `aria-label="Source {n}: {doc_title ?? 'Untitled document'}"` (replaces relying on `title`; keep `title` too).

**Source panel** (CitationPanel restyle):
- >= xl: renders in the context column position (fixed, top 0, right 0, width 360 px, full height, white, border-l), covering Case + Documents. No scrim; the answer stays readable. 160 ms fade + 8 px slide from right.
- < xl: right drawer 400 px (full width < sm) with scrim and shadow-overlay.
- Header row (56 px, border-b): "Source {n}" text-base 600 (display "Source 3", not "[c3]": strip the `c` as the pill does); close `IconButton` x, `aria-label="Close source panel"` (existing).
- Body padding 20 px: doc title text-base 600 ink (or "Untitled document"). Definition list as 2-column grid (label text-sm ink-3 width 72 px / value text-sm ink): "Filer", "Filed", "Location" with existing fallbacks "not recorded" and `¶ a–b · page n`.
- Snippet: bg sunken, radius-md, p-4, text-md ink, `whitespace-pre-wrap`, 2 px brand-red left border (the snippet is the evidence; this is the one place red marks content). Label above, text-xs 500 ink-3: "Passage".
- Action: secondary button "Open document" + external-link icon (replaces "↗" glyph and black fill); or text-sm ink-3 "No public link available for this document." Link attributes unchanged.
- **[FOUNDER] a11y**: on open move focus to the panel heading, Escape closes, focus returns to the pill; on < xl trap focus while open. These add keyboard handlers to CitationPanel (internal, no prop change). Recommended: yes.

### 6.6 Streaming status (in place of the dashed box)
Rendered where the next answer will appear, `aria-live="polite"` kept:
- Label row "Copilot" as for answers.
- Status line: 8 px dot (ink-3, 1.2 s opacity pulse; static under reduced motion) + status label text-sm ink-2 ("Checking knowledge base…", "Thinking…", tool labels - unchanged strings).
- When `progress`: thin bar under the status line, 160 px wide, 3 px high, sunken track, ink fill at `done/total`, width transition 160 ms; text-sm ink-3 tabular-nums "3/12 · {current}" (current truncated, full in `title`).
- Draft text: rendered in **ink**, text-md, `whitespace-pre-wrap`, with a 2 px x 1em ink caret blinking at 1 s (static under reduced motion). Not grey: grey reads as disabled.
- The final answer replaces this block in the same position, so there is no jump.
- Error: `Alert` danger below the conversation, `role="alert"`, existing strings.
- History loading: 2 skeleton turns (a right sunken bar 40%, then three left lines 100/92/60%).

### 6.7 Composer
- Sticky bottom of the conversation column, pb-4 (pb-[max(16px,env(safe-area-inset-bottom))] on mobile).
- **Suggested questions** (the 4 presets, unchanged strings, always visible as today): one row above the composer, horizontal scroll with no visible scrollbar on overflow, gap 8. Chip: h-8, px-3, radius-sm (not pill), 1 px line, white, text-sm ink-2; hover bg-hover ink. Disabled while streaming: ink-4 text, no opacity hack.
- Composer container: white, 1 px line-strong, radius-lg, shadow-raised, flex row, pl-4 pr-2, min-h 52 px. Focus-within: border red-600, plus focus ring. Inside: the existing `<input>` (unchanged element, `maxLength` 2000, placeholder "Ask about this proceeding…", aria-label kept), no border, text-md, flex-1; submit button: 36x36, radius-sm, red-600 fill, arrow-up icon, `aria-label="Ask"` (visible text "Ask" removed; accessible name keeps the same word). Disabled (empty or streaming): bg sunken, icon ink-4. **This is the single primary action on the chat screen.**
- Under the composer, text-xs ink-3 centered: "Answers come only from this proceeding's synced documents. Check each citation."
- Input stays an `<input>` (switching to `<textarea>` changes Enter behaviour; out of scope).

### 6.8 Thread id
Removed from the header. Shown at the bottom of the context column (after Documents): text-xs ink-3 "Thread ID" + value, `select-all`, tabular-nums. Still available for support, no longer the second thing users read.

---

## 7. Knowledge base (Documents, context column)
Section padding 20 px. All existing strings, polling, buttons and conditions preserved; only structure and styling change.

1. **Header row**: "Documents for this case" text-base 600 (existing heading text) left; secondary sm button right: "Sync documents" / "Working…" with refresh icon (spins while busy; static under reduced motion).
2. **Status badge + summary** (the existing aria-live paragraph): Badge first, derived purely from current fields:
   - `not_synced` -> neutral "Not synced"
   - `empty` -> neutral "No documents"
   - running -> neutral + Spinner "Syncing"
   - `state === "error"` -> danger "Sync failed"
   - `complete` -> success "Complete"
   - else (partial) -> warning "Incomplete"
   then the existing summary text (text-sm ink-2), then "Last checked {date}" text-xs ink-3 (date formatted as in section 5).
3. **Coverage meter** (additive, from `counts`): 6 px bar, radius-full, segments in order searchable (ink), pending (ink-4), blocked (warning), failed (danger), skipped (line-strong), each segment width = count / total_docs_on_record. `aria-hidden` because the summary text carries the same numbers. Hidden for not_synced and empty.
4. **Progress line** while running: existing strings, text-sm ink-2 tabular-nums, plus the same 3 px progress bar as chat when phase is ingesting.
5. **Messages**: existing banners become `Alert`s: sync error (danger), listing_failed (danger), warnings (warning, compact, one per line), local error (danger), empty-record note (neutral), complete (success, compact one-liner), incomplete (warning, with the existing bold sentence as the Alert title). Only one of complete/incomplete shows, as today.
6. **Document groups**: the four `<details>` keep their open defaults (Blocked, Failed open; Searchable, Skipped closed). Styling: no coloured borders. Summary row h-10, chevron rotates 90 deg (160 ms), title text-sm 500 ink, count as neutral Badge right; tone shown by a 6 px status dot before the title (success / warning / danger / ink-4). Items: py-2, divider line; title text-sm ink (safe link underlined on hover only, external icon 12 px), filer text-sm ink-3; reason text-xs ink-3; raw reason in parentheses ink-4 -> **ink-3** (ink-4 fails contrast for text). "…and N more not shown." text-xs ink-3.
7. **Upload panel** (same condition): Card with bg sunken, no blue. Title text-sm 600 "Add the documents we could not fetch"; body text-sm ink-2 (existing copy). Steps as a vertical list: step 1 secondary sm link button "Open the proceeding on the CRTC site" + external icon (number kept in text: "1. …"); step 2 secondary sm label-as-button with upload icon "2. Upload ZIP or files" / "Uploading…". File input attributes unchanged. Accepted types line text-xs ink-3: "ZIP, PDF, DOCX or HTML".
8. Upload result: existing text, text-sm ink-2 in a neutral Alert; upload_failed -> danger Alert.
9. Loading: summary skeleton (2 lines) and a 6 px skeleton bar.

---

## 8. Cases (`/cases`)

### 8.1 Layout (max-w 1200 px content, px-6 py-6)
Page header H1: "CRTC proceedings" (existing text; the rail item is "Proceedings"). Back link moves into the header as ghost sm "Back to chat" with chevron-left when `chat` is present; without `chat` the rail replaces "← All chats". Subtitle text-md ink-2 under the header: the existing two strings. No "choosing for chat X" banner (it would need a new fetch for the chat title).

### 8.2 Search and filters (form `role="search"` kept)
- Row 1: search input full width, h-10, search icon inside left, existing label kept visually as `Label` above ("Search notice number, subject or applicant"), placeholder unchanged.
- Row 2, primary filters: Status, Sector, Proceeding type, Year posted in a grid (1 col < sm, 2 col sm, 4 col lg), compact selects (h-8, text-sm), visible labels kept (text-xs 500 ink-2).
- Row 3: "More filters" disclosure (`<details>`, closed by default **unless** any of applicant, province, deadline_from, deadline_to is set, so active filters are never hidden). Summary shows "More filters" + neutral Badge with count of active hidden filters. Contents: Applicant (with datalist), Province, Deadline from, Deadline to in a 4-column grid.
- Row 4 (toolbar): "Closing soon" text-sm 500 ink-2 label + two toggle chips (h-8, radius-sm; off: secondary; on: ink fill, white text, `aria-pressed` kept), "Has documents" checkbox (16 px, line-strong border, checked = red-600 fill white check via `accent-color: var(--color-red-600)`), and right-aligned ghost "Clear all filters" (disabled = ink-4, no underline).

### 8.3 Results toolbar
Left: the existing `role="status"` count text-sm ink-2 tabular-nums; stale suffix rendered as warning text with alert-triangle icon. Right: "Sort by" and "Per page" compact selects (labels text-sm ink-3 inline).

### 8.4 Table
- Container Card, overflow-x auto, `aria-busy` kept. Header: sticky top-0 within container, bg sunken, text-xs 500 ink-3, **sentence case** (drop uppercase), h-9, border-b line.
- Rows: min-h 56 px, py-3 px-4, border-b line, hover bg-hover. Text-sm.
- Notice: 500 ink tabular-nums; link (if https) underlined on hover, external icon 12 px ink-3.
- Subject: ink, line-clamp-2 (was 3); meta line text-xs ink-3 (existing join).
- Status: Badge with dot: "Open" success, "Closed" neutral, other values neutral, text capitalised as today.
- Posted, Deadline: tabular-nums, ink-2, "—" for null. Deadline extra (presentation-only derived): if status open and deadline within 7 days of today, add warning Badge "Closes in {n} days"/"Closes today" under the date.
- Applicant: ink-2, line-clamp-2.
- Action: secondary sm "Select" (not black, not red; 25 rows of red buttons would be shouting). On row hover/focus-within it becomes primary red (one at a time, so still one primary visible). "Selecting…" with Spinner; all disabled while selecting (as today). `aria-label` unchanged.
- First load: 8 skeleton rows with the real header. Refetch: keep current rows at opacity 0.6 (as today) plus a 2 px indeterminate ink bar at the top of the card (static under reduced motion).
- Errors: `Alert` danger above the table, existing strings and `role="alert"`.
- No results: inside the card, centered py-16: search icon 24 px ink-4; "No proceedings match these filters." text-base 600; hint text-sm ink-2; secondary "Clear all filters" when filters active (was black).
- < md: the table becomes a list of cards (same data, same Select button): notice + status badge row, subject (2 lines), meta, "Deadline {date}" + applicant, Select full width. Same DOM order for screen readers is not required to match the table; keep the `<table>` for md+ only and render the list with `<ul aria-label="CRTC proceedings matching the current filters">` below md. **[FOUNDER]** This duplicates markup (CSS-switched). Alternative: keep horizontal scroll on mobile. Recommendation: cards; Rogers staff will open shared links on phones.

### 8.5 Pagination
Right-aligned under the table: text-sm ink-2 "Page {x} of {y}" (existing `aria-current`), secondary sm "Previous" and "Next" with chevrons; disabled = ink-4.

---

## 9. Responsive summary
| Width | Shell | Chat | Cases |
|---|---|---|---|
| < 640 (sm) | top bar + drawer rail | column px-4; context and source as full-width drawers; presets scroll horizontally | cards list; filters stack 1-col; "More filters" closed |
| 640-1023 | top bar + drawer rail | as above, drawers 400 px | cards until 768, table from md |
| 1024-1279 (lg) | persistent rail 256 | column 720 centered; "Documents" button opens right drawer; source as right drawer with scrim | table; filter grid 4-col |
| >= 1280 (xl) | rail | three columns; source panel overlays the context column, no scrim | table |
Touch targets >= 40 px below md (chips, icon buttons, rows).

---

## 10. Accessibility
- Landmarks: rail `<nav aria-label="Primary">`, page `<main id="main">`, context column `<aside aria-label="Case and documents">`, source panel keeps `role="complementary" aria-label="Source"` (on < xl drawer: `role="dialog" aria-modal="true" aria-labelledby` the heading; **[FOUNDER]** with 6.5).
- Skip link first in the shell: "Skip to main content" (visually hidden until focused).
- Every existing `aria-live`, `role="alert"`, `role="status"`, `aria-pressed`, `aria-busy`, sr-only caption and `aria-label` is preserved verbatim.
- Focus ring visible on every interactive element (red-600, 2 px, offset 2). Never `outline: none` without replacement.
- Colour is never the only signal: badges have words, KB groups have titles, selected pill also has `aria-pressed="true"`.
- Text minimum 12 px; meta minimum ink-3 (5.0:1 on sunken).
- Reduced motion: global rule in 1.2 plus no pulse/caret/spinner animation. **[FOUNDER]** ChatPanel's `scrollIntoView({behavior:"smooth"})` ignores CSS; recommend `behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth"` (one-line, internal).
- Upstream text: every case/filing/citation string remains a React text node. No `dangerouslySetInnerHTML` anywhere in the redesign.

---

## 11. Copy (final strings for new or moved UI; all existing strings stay unless listed)
| Where | Copy |
|---|---|
| Product name | "Proceeding Copilot" (document title stays "CRTC Proceeding Copilot") |
| Login subtitle | "Ask questions about CRTC proceedings and get answers cited to the public record." |
| Login footer | "For Rogers regulatory teams. Answers can be wrong; always check the cited source." |
| Rail nav | "New chat", "Chats", "Proceedings", "Recent", "Log out" (aria) |
| Home header buttons | "Browse proceedings", "New chat" |
| Home first run | "Ask the public record" / "Pick a CRTC proceeding. Copilot reads the documents filed on it, then answers your questions with numbered citations you can check." / "Choose a proceeding" · "Copilot syncs its documents" · "Ask, and verify each citation" / "Browse proceedings" · "New blank chat" |
| Home error [FOUNDER] | "Could not load your chats. Reload the page to try again." |
| Chat not found | "Chat not found" / "It may have been deleted, or the link is wrong." / "Back to chats" |
| No case | "Which proceeding is this chat about?" / "Copilot answers from one proceeding's public record at a time. You can't change it later." / "Choose a proceeding" |
| Case card link | "View on CRTC site" |
| Answer label | "Copilot" |
| Citation warning title | "Check before relying on this" |
| Sources row | "Sources" |
| Composer note | "Answers come only from this proceeding's synced documents. Check each citation." |
| Source panel | "Source {n}", "Passage", "Open document" |
| Context footer | "Thread ID" |
| KB badges | "Not synced", "No documents", "Syncing", "Sync failed", "Complete", "Incomplete" |
| Upload types | "ZIP, PDF, DOCX or HTML" |
| Cases | "More filters", "Closing soon", "Closes in {n} days", "Closes today", "Back to chat" |
| Skip link | "Skip to main content" |

QA note: the "Ask" button loses its visible text but keeps the accessible name "Ask"; tests using `getByRole("button", { name: "Ask" })` still pass, tests using `getByText("Ask")` will not.

---

## 12. Requirement map (audit -> new home)
| Audit item | Where it lives now |
|---|---|
| Auth gate, blank while loading (A0) | Shell renders skeleton chrome; gate logic unchanged |
| Login button, both errors, redirect (A1) | §4 card; errors as danger Alert |
| Chat list, loading, empty, row link, date (A2) | §5 list, skeleton, first-run state; date formatter |
| Log out, user email (A2) | Rail footer (§3) |
| New chat (A2) | Rail + home header primary |
| Browse proceedings link (A2) | Rail "Proceedings" + home header secondary |
| Back links (A3, A7) | Rail nav; "Back to chat" ghost in cases header |
| Chat 404 (A3) | §6.2 empty state |
| Thread id (A3) | §6.8 context footer |
| Case card: notice + title (A3) | §6.3 |
| Choose proceeding link (A3) | §6.2 no-case state, same href |
| KB shown only with case (A3) | Context column / drawer, always mounted |
| History load, auto open turn, 409 silence (A4) | Unchanged logic; skeleton turns |
| SSE token/status/tool_start/tool_end/progress/final/error/skip (A4) | §6.6 status line, progress bar, ink draft, answer in place |
| Optimistic user bubble (A4) | §6.4 user message |
| Connection lost copy (A4) | §6.6 danger Alert |
| Auto-scroll (A4) | Unchanged; reduced-motion tweak [FOUNDER] |
| Send rules, maxLength, disabled states (A4) | §6.7 composer, same element |
| 4 presets (A4) | §6.7 suggestion row |
| heading/body/note paragraphs (A4) | §6.4 |
| [cN] parsing, unmatched tokens literal (A4) | Unchanged parsing; §6.5 pill style |
| citation_valid warning (A4) | §6.4 warning Alert, same text and role |
| Feedback, disabled after rating (A4) | §6.4 icon buttons, aria-pressed |
| Plain content fallback (A4) | §6.4 |
| Citation panel fields, fallbacks, safe link (A5) | §6.5 source panel |
| KB polling 2 s (A6) | Unchanged; component never unmounted |
| KB summary, last checked (A6) | §7.2 |
| Sync button, Working…, 429 copy (A6) | §7.1, errors §7.5 |
| Progress phases (A6) | §7.4 |
| error / listing_failed / warnings / local error (A6) | §7.5 Alerts |
| empty / partial / complete / not_synced (A6) | §7.2 badge + §7.5 Alerts |
| 4 doc lists, open defaults, REASONS, truncation (A6) | §7.6 |
| Upload panel, accept list, reset, disabled (A6) | §7.7 |
| Upload result / upload_failed (A6) | §7.8 |
| URL as filter state, all 14 keys + chat (A7) | Unchanged; §8.2 controls |
| q debounce, applicant debounce + datalist (A7) | §8.2 search row, More filters |
| Facet counts, keep-selected-at-zero options (A7) | Unchanged option rendering |
| Closing soon toggles, has documents, clear all (A7) | §8.2 toolbar row |
| Count, stale note (A7) | §8.3 |
| Sort (relevance only with q), per page (A7) | §8.3 |
| Load error, select error incl. 409 (A7) | §8.4 danger Alerts |
| No results + clear (A7) | §8.4 empty state |
| Table columns, notice link, clamp, meta, sr caption (A7) | §8.4; caption kept |
| Loading opacity + aria-busy; first load (A7) | §8.4 skeleton + top bar |
| Select / Selecting…, all disabled (A7) | §8.4 |
| Pagination, aria-current (A7) | §8.5 |
| Select flow (A7) | Unchanged |

---

## 13. Deliberately avoided (so it does not look generated)
- No gradients (except the functional 24 px white fade above the composer), no blobs, no mesh backgrounds, no noise textures.
- No emoji anywhere, including feedback. No icon-library grab bag; ~18 hand-picked SVGs at one stroke weight.
- No glassmorphism, no backdrop-blur, no translucent cards.
- No purple, no blue second accent, no teal "AI" colour. One accent: Rogers red, used for the logo, the one primary action per view, focus, the active nav bar, the selected citation and the source passage rule.
- No red backgrounds or red page headers; never brand red under small text (fails 4.5:1).
- No shadow soup: two shadows, used on composer, login card and floating drawers only. Cards are bordered and flat.
- No over-rounding: 6/8/12 px; pills only for citation numbers and dots.
- No sparkle icons, "AI magic" wording, typing-dots theatre or confetti. Status says what is happening in words the backend already sends.
- No dark mode in v1 (STATE.md), no theme switcher.
- No uppercase micro-labels, no letter-spaced eyebrow text.
- No hero illustration on empty states; copy plus one small icon.
- No new dependency (no UI kit, no icon package, no animation library).
- Not changing: textarea composer, chat renaming, deleting chats, streaming cancel, chat-level case switching. All are behaviour and were left out on purpose.

## 14. Build order (for frontend-engineer)
1 tokens + font + base styles; 2 `components/ui/*` primitives and icons; 3 AppShell + BrandLogo; 4 login; 5 home; 6 chat page layout + context column/drawers; 7 ChatPanel restyle; 8 CitationPanel; 9 KnowledgeBase; 10 cases; 11 add `--color-*: initial` and fix stragglers; 12 contrast and reduced-motion pass.

## 15. Open questions for the founder
1. Logo file path (pending). Placeholder is text, not a drawn pinwheel.
2. Recent chats in the rail (extra read of existing `GET /chats`): recommend yes.
3. Small a11y behaviour additions: Escape/focus on source panel, reduced-motion scroll, home load error line: recommend yes.
4. Mobile cards for the cases table: recommend yes.
5. Login audience line: "For Rogers regulatory teams" accurate? Restrict to Rogers Google accounts?
6. Red primary buttons coexist with red danger alerts. Mitigation: alerts always carry an icon and tinted background; buttons are solid. If brand prefers, primary could be ink-black with red kept only for identity; recommend red.
