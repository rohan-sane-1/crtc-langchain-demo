# 03 - Redesign spec v2: CRTC Proceeding Copilot (Rogers)

Author: designer-craft. Date: 2026-11-26. Supersedes `03-plan.md`. Self-contained: build from this file only.
Inputs: `01-audit.md` (requirements), `02-research.md` (references), `04-critique.md` (red team), coordinator's founder-delegated defaults.

**Hard constraints.** Presentation only. No change to `frontend/lib/*`, to exported component props, to API calls (one approved exception: the sidebar reuses `GET /chats`), to SSE handling, or to data/state logic. New *UI-only* state (drawer open, logo fallback, portal target) is allowed and listed. Existing visible button and label text is kept; every change is listed in section 13.

---

## 0. Core idea
A document-grade workspace: a quiet sans for the interface, a reading serif for the evidence (answers, document titles, passages), warm neutrals, and one Rogers red used only for action and identity. The conversation is the centre; the proceeding and whether its record is complete are always in the header; documents and cited sources live in a right-hand column that never hides the answer.

Flow to a cited answer: Sign in -> New chat -> Choose a proceeding -> read the opening answer or press a suggested question -> click a numbered pill to check the passage.

---

## 1. Changes from v1 (and where the critique was not accepted)

Accepted:
- **Brand red contrast was wrong in v1** (arithmetic error in the red channel). #DA291C on white is **4.87:1**, AA for normal text. v1's separate `red-600 #C8241A` and `brand` tokens are deleted; one UI red `#DA291C`, hover `#A81E15`.
- Focus ring is ink, not red; the `:focus-visible { border-radius }` bug is removed; composer focus is ink.
- Inter replaced by **Source Sans 3** (UI) + **Source Serif 4** (answers, doc titles, passages, empty-state headline only).
- Chat header shows **notice number · proceeding title** at every width plus the KB status badge (portalled from KnowledgeBase). Chat title moves to the sidebar and `<title>`.
- Per-answer label is **"Answer"**, not "Copilot".
- Trust line rewritten so it does not overclaim; "Enter to send" hint added.
- Coverage meter, success Alert in the complete state, the 1-2-3 onboarding circles, composer shadow, bubble "tail", red passage rule and red hover "Select" are all removed.
- Type scale collapsed; **custom token names** so Tailwind's `text-sm`/`text-base` keep their default meaning for unmigrated code.
- Pills 12 px; `rounded-full` only for pills, avatar, dots.
- Scroll model, z-order, single KB element, presets wrapping, open-turn screen, `aria-current`, rail refresh, date-only parsing, checkbox, `chevron-left` icon: all specified.
- Streaming draft is no longer inside a live region; only the status text announces.
- Cases: horizontal-scroll table at all widths; no duplicate card markup.

Not accepted, with reason:
- **Critique c3** ("Upload ZIP or files" becomes "2. Upload ZIP or files"): the current code already renders `"2. Upload ZIP or files"` and `"1. Open the proceeding on the CRTC site"` (KnowledgeBase.tsx lines 262, 268). v2 keeps those strings exactly; nothing changes.
- **Critique d4** ("opening the source panel closes the context drawer"): source state lives in ChatPanel and drawer state in the chat page; linking them needs a new prop or callback, which is out of scope. Instead the z-order guarantees the source panel sits above the context drawer (section 3.4); closing it returns the user to the drawer they had open. No behaviour lost.

---

## 2. Tokens

### 2.1 Fonts (`app/layout.tsx`)
```tsx
import { Source_Sans_3, Source_Serif_4 } from "next/font/google";
const sans = Source_Sans_3({ subsets: ["latin", "latin-ext"], variable: "--font-source-sans", display: "swap" });
const serif = Source_Serif_4({ subsets: ["latin", "latin-ext"], axes: ["opsz"], variable: "--font-source-serif", display: "swap" });
// <html lang="en" className={`${sans.variable} ${serif.variable}`}>
// <body className="bg-canvas font-sans text-ink antialiased">
```
Weights used: sans 400/500/600; serif 400/600. Numbers in tables, dates and notice numbers use `tabular-nums`.

### 2.2 `app/globals.css`
```css
@import "tailwindcss";

@theme inline {
  --font-sans: var(--font-source-sans), ui-sans-serif, system-ui, "Segoe UI", sans-serif;
  --font-serif: var(--font-source-serif), ui-serif, Georgia, serif;
}

@theme {
  /* One UI red */
  --color-accent: #DA291C;          /* primary button fill, active nav bar, selected pill fill, checkbox, logo text fallback */
  --color-accent-strong: #A81E15;   /* hover/pressed on accent; danger text */

  /* Warm neutrals */
  --color-ink: #1C1B19;             /* primary text */
  --color-ink-2: #57544F;           /* secondary text, labels, all rail text */
  --color-ink-3: #6E6A64;           /* meta, placeholders, captions, disabled text on filled buttons */
  --color-ink-4: #A19D96;           /* decorative icons, disabled icon-only buttons. Never text. */
  --color-line: #E7E5E1;            /* dividers, card borders */
  --color-line-strong: #8F8B84;     /* input, select, composer and secondary-button borders */
  --color-canvas: #FFFFFF;
  --color-sunken: #F7F6F4;          /* rail, table header, passage box, disabled fill */
  --color-bubble: #F1EFEC;          /* user message */
  --color-hover: rgb(28 27 25 / 0.05);
  --color-pressed: rgb(28 27 25 / 0.09);
  --color-scrim: rgb(28 27 25 / 0.32);

  /* Status */
  --color-success: #1E6B3A;  --color-success-bg: #EEF7F1;  --color-success-line: #CFE7D8;
  --color-warning: #8A5A00;  --color-warning-bg: #FDF6E7;  --color-warning-line: #F1DDAE;
  --color-danger:  #A81E15;  --color-danger-bg:  #FDF1F0;  --color-danger-line:  #F9DEDB;

  /* Type scale: custom names; Tailwind's text-xs/sm/base/lg keep their defaults */
  --text-caption: 0.75rem;   --text-caption--line-height: 1rem;      /* 12/16 badges, pills, captions */
  --text-meta: 0.8125rem;    --text-meta--line-height: 1.25rem;      /* 13/20 table cells, labels, meta */
  --text-ui: 0.875rem;       --text-ui--line-height: 1.375rem;       /* 14/22 default UI, user message */
  --text-read: 1rem;         --text-read--line-height: 1.625rem;     /* 16/26 serif answer body, passage */
  --text-title: 1.125rem;    --text-title--line-height: 1.625rem;    /* 18/26 headers, drawer titles, answer headings */
  --text-page: 1.375rem;     --text-page--line-height: 1.75rem;      /* 22/28 page titles, empty-state titles */
  --text-display: 1.75rem;   --text-display--line-height: 2.125rem;  /* 28/34 login, first-run headline (serif) */

  --radius-sm: 6px;   /* buttons, inputs, selects, badges, chips */
  --radius-md: 8px;   /* cards, alerts, menus, table container, user bubble, passage */
  --radius-lg: 12px;  /* composer, login card */

  --shadow-raised: 0 1px 2px rgb(28 27 25 / 0.06), 0 1px 1px rgb(28 27 25 / 0.04);   /* login card only */
  --shadow-overlay: 0 8px 24px rgb(28 27 25 / 0.12), 0 2px 6px rgb(28 27 25 / 0.06);  /* drawers below xl */

  --ease-standard: cubic-bezier(0.2, 0, 0, 1);
}

@layer base {
  :focus-visible { outline: 2px solid var(--color-ink); outline-offset: 2px; }
  ::selection { background: var(--color-danger-line); }
  @media (prefers-reduced-motion: reduce) {
    *, *::before, *::after {
      animation-duration: 0.01ms !important; animation-iteration-count: 1 !important;
      transition-duration: 0.01ms !important; scroll-behavior: auto !important;
    }
  }
}
```
Spacing: Tailwind default 4 px unit. Layout uses 8, 12, 16, 24, 32, 48, 64 px only.
Motion: 120 ms colour/hover; 160 ms drawers, disclosures, fades; 200 ms is the ceiling. Easing `--ease-standard`. Every animation has a static reduced-motion state.
Radius rule: `rounded-full` only on citation pills, the avatar initial and status dots.
Last build step: add `--color-*: initial;` at the top of `@theme` and fix any leftover `neutral-*`, `blue-*`, `red-*`, `green-*`, `amber-*` classes.

### 2.3 Contrast (WCAG 2.x relative luminance; figures agree with 04-critique)
| Pair | Ratio | Use |
|---|---|---|
| ink / white | 17.2 | body |
| ink / sunken | 15.9 | rail |
| ink / bubble #F1EFEC | 15.0 | user message |
| ink-2 / white · sunken | 7.5 · 7.0 | labels, rail text |
| ink-3 / white · sunken | 5.4 · 5.0 | meta, placeholder, disabled text on sunken |
| ink-4 / white | 2.7 | decorative / disabled icon only |
| line-strong / white · sunken | 3.4 · 3.1 | component borders (1.4.11) |
| white / accent #DA291C | 4.87 | primary button text, selected pill number |
| white / accent-strong #A81E15 | 7.3 | hover |
| danger #A81E15 / danger-bg | 6.7 | danger alert |
| success / success-bg | 6.0 | Complete badge |
| warning / warning-bg · white | 5.5 · 5.9 | Incomplete badge, Closes-soon badge |
| ink focus ring / white · accent | 17.2 · 3.5 | focus visible on all surfaces incl. red buttons |
Rail text is always ink-2 or ink (ink-3 drops below 4.5 on sunken plus pressed tint).

### 2.4 Icons
`components/ui/icons.tsx`: inline SVG, 16 and 20 px, 1.5 px stroke, `currentColor`, `aria-hidden="true"`. Set: plus, search, arrow-up, chevron-down, chevron-left, chevron-right, x, external-link, thumb-up, thumb-down, upload, refresh, file, alert-triangle, alert-circle, menu, log-out. No emoji, no icon package.

---

## 3. Layout and scroll model

### 3.1 Shell (`components/AppShell.tsx`, new; used by `/`, `/chat/[id]`, `/cases`; not `/login`)
```
html, body: no scroll on shell pages (shell root is h-dvh overflow-hidden)

>= lg:  grid h-dvh grid-cols-[256px_minmax(0,1fr)]            (chat page at xl: [256px_minmax(0,1fr)_360px])
        [ RAIL ] [ MAIN = the vertical scroller ] [ CONTEXT (chat, xl only) ]
<  lg:  grid h-dvh grid-rows-[56px_minmax(0,1fr)]
        [ TOP BAR: menu button, logo, "Proceeding Copilot" ]
        [ MAIN = the vertical scroller ]
```

### 3.2 Which element scrolls
| Breakpoint | Page | Vertical scroller | Other scrollers |
|---|---|---|---|
| all | `/login` | document (`body`); no shell | none |
| all | shell pages | `<main id="main">`: `overflow-y-auto`, `scroll-padding-top: 56px` (`scroll-pt-14`) | rail recent list `overflow-y-auto` (between fixed top block and fixed user row) |
| all | `/chat/[id]` | `<main>` scrolls the conversation. Page header `sticky top-0 z-20` and composer wrapper `sticky bottom-0 z-20` are inside `<main>`. Add `scroll-padding-bottom: 160px` (`scroll-pb-40`) | presets row (below sm, `overflow-x-auto`) |
| >= xl | `/chat/[id]` | context `<aside>` is a grid column with its own `overflow-y-auto`, full height | source panel `overflow-y-auto` |
| < xl | `/chat/[id]` | context `<aside>` as fixed drawer with own `overflow-y-auto` | source panel `overflow-y-auto` |
| all | `/cases` | `<main>` | table card `overflow-x-auto` (table `min-w-[56rem]`, as today). Table header is **not** sticky (a sticky header inside an x-scroll container sticks to that container, not to `<main>`). |
| < lg | any shell page | `<main>` | nav drawer `overflow-y-auto` |

No ancestor of ChatPanel or CitationPanel may have `transform`, `filter` or `contain` (they would break `position: fixed`). `scrollIntoView` in ChatPanel then scrolls `<main>`, its nearest scroll container.

Making the composer sit at the bottom when the conversation is short: in the chat page, `<main>` contains `div.flex.min-h-full.flex-col` -> header (sticky) -> conversation wrapper `flex flex-1 flex-col` -> ChatPanel `<section>` with `flex flex-1 flex-col` -> message list `flex-1` -> composer wrapper `sticky bottom-0`.

### 3.3 Rail
- Background sunken, `border-r border-line`, `flex flex-col`, full height.
- Top block (h-14, px-4, flex items-center gap-3): `BrandLogo` (20 px tall), a 16 px `border-l border-line`, text "Proceeding Copilot" `text-ui font-600 text-ink`. Whole block links to `/`.
- `New chat` button: secondary, full width minus 16 px margins, plus icon, visible text **"New chat"**. Calls the same `POST /chats` then `router.push(/chat/{id})` as home does today. This is the only "New chat" button in the app (home no longer has its own; see 5), so there is never a duplicate.
- Nav (`<nav aria-label="Primary">`, list of links, h-8 rows, px-3, gap-3 icon): "Chats" -> `/`, "Proceedings" -> `/cases`. Row text `text-ui text-ink-2`; hover `bg-hover text-ink`; active (pathname match): `bg-canvas text-ink font-500`, a 2 x 16 px accent bar at the row's left edge, `aria-current="page"`.
- **Recent** (section label "Recent", `text-caption font-500 text-ink-2`, px-3 pt-4 pb-1): up to 20 chats from `GET /chats`, in API order. Row: h-8, px-3, `text-ui text-ink-2`, single line truncate, full title in `title`. Active chat (pathname `/chat/{id}`): same active treatment as nav, `aria-current="page"`. Fetch rules: only after `user` is non-null (passed in as a prop, see below; never before, so no 401 storms); refetch when `pathname` changes. Errors: silently show nothing (the home page has the visible error line). Loading: 4 skeleton rows.
- User row (bottom, border-t line, h-14, px-4): 24 px circle (`rounded-full bg-canvas border border-line text-caption text-ink-2`) with the first letter of the email; email `text-meta text-ink-2` truncate; ghost sm button with log-out icon and visible text **"Log out"** calling the existing `POST /auth/logout` then `router.replace("/login")`.
- AppShell props (new component, so new props are allowed): `{ user: User | null; children: ReactNode; context?: ReactNode }`. When `user` is null it renders the chrome with skeletons for recent and user row.
- Below lg: rail hidden; top bar (h-14, bg-canvas, border-b line): `IconButton` menu (`aria-label="Open navigation"`, `aria-expanded`), BrandLogo, product name. The menu opens the same rail element as a left drawer: `fixed inset-y-0 left-0 z-50 w-[280px] shadow-overlay` with a scrim; closed state is `max-lg:hidden`. Escape or scrim click closes; focus moves to the first rail link on open and back to the menu button on close. Drawer closes on route change. UI state: `navOpen` (new, in AppShell).
- Skip link, first focusable element: "Skip to main content" -> `#main`, `sr-only focus:not-sr-only` positioned top-left.

### 3.4 Z-order (below xl only one of nav/context is expected open; source may sit above context)
| Layer | z |
|---|---|
| sticky page header, sticky composer | 20 |
| scrim (nav or context drawer) | 40 |
| nav drawer, context drawer | 50 |
| source scrim (below xl) | 55 |
| source panel | 60 |

### 3.5 BrandLogo (`components/ui/BrandLogo.tsx`, new)
- Renders `<img src="/rogers-logo.png" alt="Rogers" className="h-5 w-auto" />` (h-7 on login). Add `// eslint-disable-next-line @next/next/no-img-element` (intrinsic size unknown until the file arrives).
- Fallback: UI state `failed`. Set by `onError`, **and** in a mount effect check `img.complete && img.naturalWidth === 0` (an error during SSR/before hydration does not fire React's `onError`). When failed, render `<span className="text-title font-600 text-accent">Rogers</span>` (accessible name "Rogers"). No drawn pinwheel.
- The founder drops the file at `frontend/public/rogers-logo.png`. Never recolour it, never place it on red, keep 8 px clear space.

---

## 4. Primitives (`components/ui/`, new, presentational)

| Component | Spec |
|---|---|
| Button `primary` | `bg-accent text-white`, `text-ui font-500`, h-9 px-4, radius-sm. Hover/pressed `bg-accent-strong`. **One per view.** |
| Button `secondary` | `bg-canvas border border-line-strong text-ink`; hover `bg-hover`. |
| Button `ghost` | no border, `text-ink-2`; hover `bg-hover text-ink`. |
| size `sm` | h-8 px-3 `text-meta`. |
| Disabled, filled/bordered buttons | `bg-sunken border-line text-ink-3 cursor-not-allowed`. One treatment for primary and secondary. |
| Disabled, ghost/icon buttons | icon/text `text-ink-4`, no background. |
| IconButton | 32x32 (40x40 below md), radius-sm, ghost styling, required `aria-label`. |
| Input / Select | h-9, radius-sm, `border-line-strong bg-canvas text-ui`, placeholder `text-ink-3`; focus: `border-ink` + global ring. Select: native, `appearance-none`, chevron-down as background SVG, `pr-8`. Date: native. `sm` = h-8 `text-meta`. |
| Checkbox | native 16 px, `accent-color: var(--color-accent)`. No custom border. |
| Label | `text-meta font-500 text-ink-2 mb-1.5`. |
| Badge | h-5 px-2 radius-sm `text-caption font-500`; tones neutral (`bg-sunken text-ink-2`), success, warning, danger; optional 6 px dot. |
| Alert | radius-md, `border` tone-line, tone-bg, p-3, 16 px icon, optional title (`font-500`), body `text-meta`. Keeps whatever `role` the current element has. Tones: danger, warning, neutral. |
| Card | `bg-canvas border border-line radius-md`, no shadow. |
| Skeleton | `bg-sunken radius-sm animate-pulse` (static under reduced motion). |
| Spinner | 14 px ring, `text-ink-3`, 700 ms spin; reduced motion: static. |
| format helpers (`components/ui/format.ts`) | `parseDateOnly("YYYY-MM-DD")` -> local `new Date(y, m-1, d)` (never `new Date(str)`, which is UTC midnight and shows yesterday in Toronto in the evening). `fmtDate(d)`: `Intl.DateTimeFormat("en-CA", {month:"short", day:"numeric"})`, adding `year:"numeric"` when not the current year. `fmtDateTime(iso)` for timestamps (`last_synced_at`, `updated_at`): same, plus full `toLocaleString()` in a `title`. `daysUntil(dateOnly)`: whole local days from today. |

---

## 5. Login (`/login`, no shell)
- Body bg sunken; centered card `w-full max-w-[400px]` (16 px side gutter on mobile), `bg-canvas radius-lg shadow-raised p-10` (p-6 below sm).
- Stack, left-aligned, gap-4: BrandLogo (h-7) / H1 **"CRTC Proceeding Copilot"** (unchanged text) in `font-serif text-display font-600` / subtitle `text-ui text-ink-2`: "Answers about CRTC proceedings, cited to the documents on the public record." / Google button: `GoogleLogin` with documented visual props only: `theme="outline" size="large" shape="rectangular" text="signin_with" width="320"` (renders "Sign in with Google") / error: danger Alert, existing strings, keep it a `<p>` inside the Alert so text matches.
- Below card, `text-caption text-ink-3` centered: "Answers can be wrong. Always check the cited source."
- No claim about who may sign in.

---

## 6. Home (`/`)
`<AppShell user={user}>`; page renders shell with skeleton while `user` is null (instead of returning null).

Page header (sticky, h-14, px-6, `border-b border-line bg-canvas`): H1 **"Your chats"** (unchanged) `text-title font-600`. Right, only when `chats` is non-empty: secondary link-button **"Browse CRTC proceedings"** (unchanged text) -> `/cases`. Header actions hidden while loading and when there are 0 chats.

Content `max-w-[880px] mx-auto px-6 py-8`:
- **List**: Card; rows h-14 px-4 `border-b border-line last:border-0`; the row is the existing `<Link>`. Title `text-ui font-500 text-ink` truncate; right: `fmtDateTime(updated_at)` `text-meta text-ink-3 tabular-nums`. Hover `bg-hover`.
- **Loading**: Card with 5 skeleton rows (title 40%, date 64 px). The word "Loading…" stays as `sr-only` text so the state is still announced and findable.
- **First run (0 chats)**: no card; centered block `max-w-[480px] mx-auto mt-16`:
  - `text-meta text-ink-3`: **"No chats yet."** (existing string kept)
  - `font-serif text-display font-600`: "Ask the public record."
  - `text-ui text-ink-2`: "Choose a CRTC proceeding. Copilot checks its documents, adds new ones it can read, and answers with numbered citations to the exact passage."
  - Actions (gap-3): primary **"Browse CRTC proceedings"** -> `/cases`. (The rail's "New chat" covers blank chats; no second button.)
- **Error line** (approved addition): add `.catch` to the existing `/chats` call that sets a UI flag; render danger Alert `role="alert"`: "Could not load your chats. Reload the page to try again." Skeleton is hidden when the flag is set.

---

## 7. Chat page (`/chat/[id]`)

### 7.1 Structure
`<AppShell user={user} context={<ContextColumn/>}>` where the context column is rendered by the chat page (it owns `chat` and `theCase`). One `<aside aria-label="Case and documents">` element at every width:
- `>= xl`: `xl:static xl:block xl:w-[360px] xl:border-l xl:border-line xl:overflow-y-auto` (third grid column, full height).
- `< xl`: `fixed inset-y-0 right-0 z-50 w-full sm:w-[400px] bg-canvas shadow-overlay overflow-y-auto`; when closed add `max-xl:hidden` (display none: removed from focus order and accessibility tree, but **the React tree stays mounted**, so KnowledgeBase keeps its polling and state). When open, a scrim `fixed inset-0 z-40 bg-scrim xl:hidden` closes it on click; Escape closes it; focus moves to the aside's close button on open and back to the "Documents" button on close. UI state: `contextOpen` (new, in chat page).
- Never render KnowledgeBase twice; never unmount it on breakpoint change.

### 7.2 Page header (sticky top-0 z-20, h-14, px-6, `bg-canvas border-b border-line`, flex items-center gap-3)
- Left, `min-w-0 flex-1`, one line, `truncate`:
  - With a case and `theCase` loaded: `<span class="text-meta font-500 text-ink-2 tabular-nums">{notice_number}</span>` + `<span aria-hidden class="text-ink-4"> · </span>` + `<span class="text-ui font-600 text-ink">{title}</span>`; `title` attribute on the wrapper = `"{notice} · {title}"`. Plain text nodes only. This is the H1 (`<h1>` wraps both spans).
  - With a case still loading: skeleton bar 280 px.
  - No case: H1 = chat title (`text-ui font-600`).
- `<div id="kb-status-slot" />` (KnowledgeBase portals its status badge here; empty when no case).
- Below xl, when a case is attached: ghost sm button, file icon, visible text "Documents", `aria-expanded={contextOpen}`, `aria-controls` the aside id.
- Document title: render `<title>{chat.title} · CRTC Proceeding Copilot</title>` in the page (React 19 hoists it).

### 7.3 States
- `user` null: shell skeleton + header skeleton + two skeleton turns.
- Not found: centered in main, `max-w-[440px] mt-24`: **"Chat not found."** (existing string) `text-page font-600`; `text-ui text-ink-2` "It may have been deleted, or the link is wrong."; secondary link-button "Back to your chats" -> `/`.
- **No case attached**: centered, `max-w-[440px] mt-24`: 40 px file icon in `bg-sunken radius-md` square; `text-page font-600` "Which proceeding is this chat about?"; `text-ui text-ink-2` "Copilot answers from one proceeding's public record at a time. You can't change it later."; primary link-button with the existing text **"Choose a CRTC proceeding for this chat"** -> `/cases?chat={id}` (same href). No composer, no aside, no Documents button.
- Case attached, `theCase` loading: header skeleton; conversation skeleton.

### 7.4 Context column content (top to bottom)
1. Header row h-14 px-5 `border-b border-line`: "Case" `text-meta font-600 text-ink-2`; below xl a ghost sm close button with x icon and visible text "Close", `aria-label="Close documents"`.
2. Case card (px-5 py-4, `border-b border-line`): notice `text-meta font-500 text-ink-2 tabular-nums`; title `font-serif text-ui text-ink` (full, not clamped); if `safeHref(theCase.source_url)` a ghost sm link "View on CRTC site" + external-link icon, `target="_blank" rel="noopener noreferrer"`.
3. `<KnowledgeBase caseId sourceUrl />` (section 9), unchanged props.
4. Footer px-5 py-4 `text-caption text-ink-3`: existing string **"Thread id: {chat.id}"**, `select-all tabular-nums`.

---

## 8. Conversation (`components/ChatPanel.tsx`; props unchanged)

### 8.1 Column
`<section aria-label="Conversation">` becomes `mx-auto flex w-full max-w-[720px] flex-1 flex-col px-4 sm:px-6`. Message list `flex-1 space-y-8 pt-8 pb-6`.

### 8.2 Messages
- **User**: `ml-auto max-w-[85%] bg-bubble text-ink text-ui radius-md px-4 py-3 whitespace-pre-wrap`. Uniform corners.
- **Answer** (assistant): no bubble, no border.
  - Label row: "Answer" `text-meta font-600 text-ink-2 mb-2`.
  - `citation_valid === false`: warning Alert at the top, `role="alert"` kept, body = the existing sentence verbatim, no added title.
  - Paragraphs: `heading` -> `font-serif text-title font-600 text-ink mt-6 first:mt-0`; `body` -> `font-serif text-read text-ink mt-3 first:mt-0`; `note` -> `font-sans text-meta text-ink-3 mt-3 border-l-2 border-line pl-3` (italic removed). Plain `content` fallback uses the body style.
  - **Sources row** (derived only from `structured.paragraphs[*].citations`, deduped by object identity, in first-appearance order): `mt-4 flex flex-wrap items-center gap-2`; label "Sources" `text-meta font-500 text-ink-2`; up to 6 chips: button h-7 px-2 radius-sm `border border-line bg-canvas text-meta text-ink-2`, content = number pill + `doc_title` truncated `max-w-[160px]`; then "+{n} more" `text-meta text-ink-3` (not a button). Chip click calls the same `onCite`. Chip `aria-label="Source {n}: {doc_title ?? 'Untitled document'}"`. Hidden when there are no citations.
  - **Feedback** (only when `run_id`): `mt-3 flex items-center gap-1 text-meta text-ink-3`: existing text "Was this helpful?", then two IconButtons with the existing `aria-label`s "Helpful" / "Not helpful", icons thumb-up / thumb-down replacing the emoji. Selected: `bg-sunken text-ink`, `aria-pressed="true"`. After rating both stay disabled (existing logic); the unselected one shows `text-ink-4` with no background.

### 8.3 Citation pill (inline, inside paragraphs)
- `inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-full px-1 mx-0.5 align-[1px] font-sans text-caption font-600 tabular-nums bg-sunken text-ink-2 border border-line`. Label is the number, as today.
- Hover `bg-hover text-ink`. Focus: global ink ring.
- Selected (the citation object currently open; compare `cite === citation` by identity, ids repeat across answers): `bg-accent text-white border-accent` (4.87:1), `aria-pressed="true"`. Implementation: pass the open citation to the non-exported `Paragraph`/`Answer` helpers (internal props; `ChatPanel`'s exported props unchanged).
- Keep `title={doc_title}`; add `aria-label="Source {n}: {doc_title ?? 'Untitled document'}"`.
- Unmatched `[cN]` tokens stay literal text (existing logic).

### 8.4 Streaming block (replaces the dashed box, same position)
- Container: no border. Label row "Answer" as above.
- Status line, the **only** live region: `<p aria-live="polite" class="flex items-center gap-2 text-meta text-ink-2">` 8 px `rounded-full bg-ink-3` dot with 1.2 s opacity pulse (static under reduced motion) + the existing `status` string ("Checking knowledge base…", "Thinking…", tool labels such as "Searching documents…").
- Progress (when set): under the status line, `flex items-center gap-3`: bar `h-[3px] w-40 bg-sunken` with `bg-ink` fill at `done/total` (width transition 160 ms) + `text-meta text-ink-3 tabular-nums` "{done}/{total}" and " · {current}" truncated with `title`. This text sits outside the live region.
- Draft: `font-serif text-read text-ink whitespace-pre-wrap mt-3`, `aria-hidden="true"` (the final answer is what assistive tech reads). Trailing caret: `inline-block w-0.5 h-[1em] bg-ink align-[-2px]` blinking at 1 s, static under reduced motion.
- When `final` arrives the answer renders in this same position (existing logic), so nothing jumps.
- **Open turn** (new chat with a case, no messages): the screen shows only this block with "Checking knowledge base…", the presets visible and disabled, and the composer disabled. No other first-run copy.
- History loading: two skeleton turns (right bar 40% in bubble colour; left three lines 100/92/60%). Keep "Loading…" as `sr-only` text.
- Error: danger Alert `role="alert"`, existing strings, below the list.

### 8.5 Composer (sticky bottom-0 z-20)
Wrapper: `bg-canvas` with a 24 px fade above it (`before:` pseudo, `linear-gradient(to bottom, transparent, var(--color-canvas))`, the only gradient in the app), `pb-4` (`pb-[max(1rem,env(safe-area-inset-bottom))]` below sm).
1. **Presets** (4 existing strings, always rendered as today): `flex gap-2 mb-3`; `sm:flex-wrap`; below sm `overflow-x-auto` with a visible thin scrollbar. Chip: h-8 px-3 radius-sm `border border-line bg-canvas text-meta text-ink-2 whitespace-nowrap`; hover `bg-hover text-ink`; disabled (streaming) ghost-disabled treatment (`text-ink-4`, border-line).
2. **Composer** (existing `<form>`): `flex items-center gap-2 radius-lg border border-line-strong bg-canvas pl-4 pr-2 min-h-[52px]`, `focus-within:border-ink focus-within:ring-1 focus-within:ring-ink` (no red, no shadow). The existing `<input>` unchanged in attributes; classes: `flex-1 min-w-0 bg-transparent text-ui text-ink placeholder:text-ink-3 outline-none` (the container's focus-within border is its focus indicator). Submit: primary sm button, arrow-up icon + visible text **"Ask"** (unchanged), `h-9 px-3`. Disabled: filled-disabled treatment (sunken, ink-3).
3. Trust line under the composer, `mt-2 text-caption text-ink-3 text-center`: **"Copilot searches this proceeding's synced documents. Check each citation before relying on it. Enter to send."**
Input stays an `<input>` (a textarea would change Enter behaviour).

### 8.6 Scroll behaviour (approved a11y addition)
In ChatPanel's existing scroll effect: `behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth"`. Nothing else in the effect changes.

---

## 9. Source panel (`components/CitationPanel.tsx`; props unchanged)
- Element keeps `role="complementary" aria-label="Source"`. Position: `fixed inset-y-0 right-0 z-60 overflow-y-auto bg-canvas border-l border-line`, width `w-full sm:w-[400px] xl:w-[360px]`. At xl it exactly covers the context column (no scrim, the answer stays visible). Below xl add `shadow-overlay` and a sibling scrim `fixed inset-0 z-55 bg-scrim xl:hidden` that calls `onClose`.
- Enter: 160 ms fade + 8 px slide from the right; reduced motion: none.
- Header (h-14 px-5 `border-b border-line flex items-center justify-between`): `<h2 tabIndex={-1}>` "Source {n}" (`n` = `citation.id` without the leading `c`; v1 showed "[c3]") `text-ui font-600`; close: ghost sm button, x icon + visible text **"Close"**, `aria-label="Close source panel"` (both unchanged).
- Body px-5 py-5 space-y-5:
  - Doc title `font-serif text-title font-600 text-ink`, fallback "Untitled document".
  - `<dl>` as grid `grid-cols-[72px_1fr] gap-x-3 gap-y-1.5 text-meta`; dt `text-ink-3` "Filer", "Filed", "Location" (the trailing ": " is dropped from the dt text); dd `text-ink`, fallbacks "not recorded", location `¶ a` / `¶ a–b` + ` · page n` (unchanged logic).
  - "Passage" `text-caption font-500 text-ink-3`, then `<blockquote>` `bg-sunken radius-md p-4 border-l-2 border-ink font-serif text-read text-ink whitespace-pre-wrap`.
  - Link: secondary button "Open document" + external-link icon (the " ↗" glyph is dropped), same `href`/`target`/`rel`; or `text-meta text-ink-3` "No public link available for this document."
- Focus (approved addition, internal to CitationPanel): on mount and whenever `citation` changes, focus the h2; Escape calls `onClose`; on unmount restore focus to the element that was focused before opening (store `document.activeElement` on mount). Below xl, Tab and Shift+Tab cycle within the panel.
- All upstream fields stay React text nodes.

---

## 10. Knowledge base (`components/KnowledgeBase.tsx`; props, polling, requests and conditions unchanged)
Section `px-5 py-5 space-y-4`, keeps `aria-label="Knowledge base"`.

1. **Status badge, portalled** to `#kb-status-slot` in the chat header with `createPortal` (UI state: `slot`, set in a mount effect via `document.getElementById("kb-status-slot")`; render nothing until found). Not shown inside the section (one badge only). Mapping, from existing fields only:
   | Condition (first match) | Badge |
   |---|---|
   | `status` null | Skeleton 64x20 |
   | running (`queued/listing/ingesting`) or `uploading` | neutral + Spinner "Syncing" |
   | `state === "error"` | danger "Sync failed" |
   | `record_state === "not_synced"` | neutral "Not synced" |
   | `record_state === "empty"` | neutral "No documents" |
   | `complete` | success "Complete" |
   | else | warning "Incomplete" |
2. Header row: H2 "Documents for this case" (unchanged) `text-ui font-600`; right: secondary sm button, refresh icon (spins while busy; static under reduced motion), text unchanged "Sync documents" / "Working…".
3. Summary (existing `aria-live` `<p>` and strings) `text-meta text-ink-2`; "Last checked {fmtDateTime}" `text-caption text-ink-3` (string prefix "Last checked " unchanged).
4. Progress (existing aria-live `<p>`, strings unchanged) `text-meta text-ink-2 tabular-nums`; when `phase === "ingesting"` add the 3 px progress bar from 8.4 above the text.
5. Messages (existing strings, existing conditions):
   - sync error, `listing_failed`, local `error`, `upload_failed`: danger Alert.
   - each `warnings[]` item: warning Alert, compact (`py-2`).
   - empty-record note: neutral Alert.
   - complete: plain `text-meta text-ink-2` sentence, **no Alert** (the badge already says Complete).
   - incomplete: warning Alert; the existing `<strong>` sentence stays as the first line.
6. Document groups (four existing `<details>`, open defaults unchanged: Blocked and Failed open; Searchable and Skipped closed): `border-t border-line` between groups, no coloured borders. `<summary>` h-10 flex items-center gap-2, custom marker (chevron-right rotating 90 deg, 160 ms; `list-none` + `[&::-webkit-details-marker]:hidden`), 6 px dot (Searchable success, Blocked warning, Failed danger, Skipped ink-4), title `text-meta font-500 text-ink`, count shown as existing "({total})" text kept inside the summary, styled `text-ink-3 tabular-nums`. Items: `py-2 border-t border-line first:border-0`; title `text-meta text-ink` (safe link: underline on hover, 12 px external-link icon); filer `text-ink-3`; reason line `text-caption text-ink-3`, raw reason in parentheses `text-ink-3` (v1's ink-4 failed contrast). "…and N more not shown." `text-caption text-ink-3`.
7. Upload panel (existing condition): Card `bg-sunken p-4 space-y-2`, no blue. H3 "Add the documents we could not fetch" `text-meta font-600 text-ink`; body (existing copy) `text-meta text-ink-2`. Actions stacked `flex flex-col items-start gap-2`: secondary sm link-button with external-link icon, text unchanged "1. Open the proceeding on the CRTC site"; secondary sm `<label>` with upload icon, text unchanged "2. Upload ZIP or files" / "Uploading…", file input attributes unchanged. Then `text-caption text-ink-3` "ZIP, PDF, DOCX or HTML".
8. Upload result `text-meta text-ink-2` (existing text, existing `aria-live`).
9. Loading (`status` null): two skeleton lines.

---

## 11. Cases (`/cases`; URL model, debounces, requests and select flow unchanged)
`<AppShell user={user}>`; content `max-w-[1200px] mx-auto px-6 py-6`.

### 11.1 Header
Sticky page header h-14: H1 **"CRTC proceedings"** (unchanged) `text-title font-600`. When `chat` is present, the back link becomes a ghost sm link-button before the H1: chevron-left icon + "Back to chat" (the "← " glyph is replaced by the icon). Without `chat` the "← All chats" link is removed (the rail's "Chats" replaces it). Subtitle (existing two strings) `text-ui text-ink-2` at the top of the content.

### 11.2 Filters (existing `<form role="search" aria-label="Filter proceedings">`), Card p-4 space-y-4
1. Search: existing label text, Label style; input h-10 with search icon inset left (`pl-9`), placeholder unchanged.
2. Primary filters grid (`grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3`): Status, Sector, Proceeding type, Year posted. Select `sm` size; labels unchanged.
3. **More filters**: `<details>` with `open` when any of `applicant`, `province`, `deadline_from`, `deadline_to` is in the URL (computed at render; active filters are never hidden). Summary: ghost sm style "More filters" + chevron + neutral Badge with the count of those four that are set (hidden at 0). Content: same 4-column grid with Applicant (+ existing datalist), Province, Deadline from, Deadline to; labels unchanged.
4. Toolbar row (`flex flex-wrap items-center gap-2`): existing "Closing soon:" label `text-meta font-500 text-ink-2`; two toggle buttons (h-8 px-3 radius-sm `text-meta`; off = secondary; on = `bg-ink text-white border-ink`; `aria-pressed` kept; text unchanged "Next 7 days (n)"); "Has documents (n)" native checkbox + label `text-meta`; right-aligned ghost sm "Clear all filters" (no underline; disabled = ghost-disabled).

### 11.3 Results toolbar (`flex flex-wrap items-center justify-between gap-3 mt-6 mb-3`)
Left: existing `role="status"` count `text-meta text-ink-2 tabular-nums`; the stale suffix gets an inline alert-triangle icon and `text-warning`. Right: "Sort by" and "Per page" labels `text-meta text-ink-3`, `sm` selects.

### 11.4 Table (horizontal scroll at every width; no card duplicate)
- Container: Card `overflow-x-auto`, `aria-busy` kept; table `min-w-[56rem] w-full text-meta`.
- `thead`: `bg-sunken border-b border-line`; th `h-9 px-4 text-left text-caption font-500 text-ink-3`, sentence case (the `uppercase` class is removed; header text is unchanged).
- Rows: `border-b border-line last:border-0 hover:bg-hover align-top`; td `px-4 py-3`.
  - Notice: `font-500 text-ink tabular-nums whitespace-nowrap` (was mono); link when https: underline on hover, 12 px external icon `text-ink-3`.
  - Subject: `text-ink line-clamp-2`; meta `text-caption text-ink-3 mt-1` (existing join).
  - Status: Badge with dot: "open" success, "closed" neutral, anything else neutral; text stays `capitalize` of the existing value.
  - Posted, Deadline: `fmtDate(parseDateOnly(v))` `text-ink-2 tabular-nums whitespace-nowrap`, "—" for null; full ISO in `title`. Deadline extra: when status is open and `daysUntil` is 0..7, a warning Badge under the date: "Closes today" / "Closes tomorrow" / "Closes in {n} days".
  - Applicant: `text-ink-2 line-clamp-2`.
  - Action: secondary sm "Select" / "Selecting…" (with Spinner), always secondary, `aria-label` unchanged, all disabled while selecting (existing).
- First load (`data` null): real `thead` + 8 skeleton rows.
- Refetch: existing `opacity-60` on the container + a 2 px indeterminate `bg-ink` bar across the top edge of the card (static 30%-width bar under reduced motion).
- Errors (existing `role="alert"` and strings): danger Alerts above the table.
- No results (existing condition and strings): inside a Card `py-16 text-center`; 24 px search icon `text-ink-4`; "No proceedings match these filters." `text-ui font-600`; hint `text-meta text-ink-2`; secondary "Clear all filters" when filters are active.

### 11.5 Pagination (existing condition)
`mt-4 flex items-center justify-end gap-3`: secondary sm "Previous" with chevron-left; existing `aria-current` span "Page {x} of {y}" `text-meta text-ink-2 tabular-nums`; secondary sm "Next" with chevron-right.

---

## 12. Responsive summary
| Width | Shell | Chat | Cases |
|---|---|---|---|
| < 640 | top bar + nav drawer | column px-4; context and source full-width drawers; presets scroll horizontally | table scrolls horizontally inside its card; filters 1 col |
| 640-1023 | top bar + nav drawer | drawers 400 px; presets wrap | filters 2 col |
| 1024-1279 | rail 256 | column 720 centred; "Documents" button opens context drawer; source drawer with scrim | filters 4 col |
| >= 1280 | rail | three columns; source panel covers context column, no scrim | same |
Touch targets below md: 40 px for icon buttons, chips and toggles.

---

## 13. Text changes (everything not listed is unchanged)
| Where | Before | After | Test impact |
|---|---|---|---|
| Feedback buttons | 👍 / 👎 visible | thumb icons; `aria-label` "Helpful"/"Not helpful" unchanged | `getByText("👍")` breaks; query by role+name |
| Source panel heading | "Source [c3]" | "Source 3" | text change |
| Source panel dt | "Filer: " "Filed: " "Location: " | "Filer" "Filed" "Location" | exact-text queries break |
| Source panel link | "Open document ↗" | "Open document" + icon | exact-text breaks |
| Chat page back link | "← All chats" | removed; rail "Chats" | |
| Cases back link | "← Back to chat" / "← All chats" | "Back to chat" + icon / removed | |
| Home | email + "Log out" in header; "New chat" button | both moved into the rail (same visible text, one instance each) | same names, new location |
| Home loading | "Loading…" visible | skeleton + `sr-only` "Loading…" | still findable |
| Answer label | (none) | "Answer" | new |
| Login | H1 only | + subtitle, + caution line | new |
| Chat not found | "Chat not found." | same + new sentence + "Back to your chats" | new |
| No-case state | link text only | + heading + sentence; link text unchanged | new |
| Cases table header | uppercase via CSS | sentence case via CSS (same DOM text) | none |
| New strings | | "Proceeding Copilot", "Chats", "Proceedings", "Recent", "Documents", "Case", "Close" (documents aside), "View on CRTC site", "Sources", "Passage", "More filters", "Closes today/tomorrow/in n days", KB badges ("Syncing", "Sync failed", "Not synced", "No documents", "Complete", "Incomplete"), "ZIP, PDF, DOCX or HTML", "Ask the public record.", first-run body, trust line, chat-list error line, "Skip to main content", "Open navigation" | |

Kept exactly: "CRTC Proceeding Copilot", "Your chats", "No chats yet.", "Browse CRTC proceedings", "New chat", "Log out", "Thread id: …", "Choose a CRTC proceeding for this chat", "Chat not found.", all four presets, "Ask", "Your question" (aria), "Ask about this proceeding…", "Was this helpful?", "Close", "Close source panel", "Documents for this case", "Sync documents", "Working…", every KB message and REASONS string, "1. Open the proceeding on the CRTC site", "2. Upload ZIP or files", "Uploading…", every cases label, option, button, error, count and pagination string, "Select", "Selecting…".

---

## 14. Accessibility checklist
- Landmarks: skip link; `<nav aria-label="Primary">`; `<main id="main">`; `<aside aria-label="Case and documents">`; source panel `role="complementary" aria-label="Source"`.
- `aria-current="page"` on the active nav row and active recent chat.
- All existing `aria-live`, `role="alert"`, `role="status"`, `aria-pressed`, `aria-busy`, `sr-only` caption and `aria-label`s preserved. Change: the streaming live region now wraps only the status line; the draft is `aria-hidden`.
- Ink focus ring on every focusable element; the composer's replacement indicator is its `focus-within` ink border + 1 px ring.
- Drawers: closed = `display:none` (not focusable); open = Escape closes, focus moves in and returns.
- `scroll-padding` on `<main>` keeps focused elements clear of the sticky header and composer (2.4.11).
- Colour never the only signal (badges have words, pill selection has `aria-pressed`).
- Minimum text 12 px; text colours never lighter than ink-3.
- Reduced motion: global CSS rule + static pulse/caret/spinner/indeterminate bar + `auto` scroll in ChatPanel.
- No `dangerouslySetInnerHTML`; all upstream text stays text nodes.

---

## 15. Deliberately avoided
- Gradients (except the 24 px functional fade above the composer), blobs, mesh, noise, glass, backdrop blur.
- Emoji and icon grab-bags; 17 SVGs at one stroke.
- Purple, blue or teal "AI" accents; any second accent. Red only for primary action, active nav, selected citation, checkbox, logo fallback. Not for focus, not for evidence, not for hover effects.
- Red as a background for anything larger than a button or pill.
- Shadow on cards and the composer. Two shadows total: login card, floating drawers.
- Over-rounding; message "tails"; pill-shaped buttons.
- Sparkles, "magic" copy, typing-dot theatre, numbered onboarding circles, coverage meters that repeat the text.
- Uppercase eyebrows and letter-spaced labels.
- Dark mode (v1 is light only, STATE.md).
- New dependencies (fonts come through `next/font`).
- Behaviour changes: textarea composer, chat rename/delete, cancel streaming, auto-closing drawers across components.

---

## 16. Per-file change list
| File | Changes |
|---|---|
| `frontend/app/globals.css` | Replace with section 2.2 (tokens, base focus, selection, reduced motion). Final step: `--color-*: initial`. |
| `frontend/app/layout.tsx` | Add Source Sans 3 + Source Serif 4 via `next/font/google` (2.1); font variables on `<html>`; body classes `bg-canvas font-sans text-ink antialiased`. Metadata unchanged. |
| `frontend/app/login/page.tsx` | Card layout, BrandLogo, serif H1 (same text), subtitle, Google button visual props, Alert-styled error, caution line (section 5). Handlers unchanged. |
| `frontend/app/page.tsx` | Wrap in `AppShell user={user}` and render while user is null; remove header email/Log out/New chat (moved to rail); sticky header with "Your chats" + "Browse CRTC proceedings" (only when chats exist); list card, `fmtDateTime`, skeleton with sr-only "Loading…", first-run block, `.catch` -> error Alert (section 6). `newChat`/`logout` functions move into AppShell. |
| `frontend/app/chat/[id]/page.tsx` | AppShell with context column; one `<aside>` (7.1) holding case card, KnowledgeBase, "Thread id" footer; sticky header with notice · title H1, `#kb-status-slot`, "Documents" button; `<title>`; not-found, no-case and loading states; flex-column structure for the sticky composer (3.2). New UI state: `contextOpen`. Data effects unchanged. |
| `frontend/app/cases/page.tsx` | AppShell; header with H1 and "Back to chat" ghost button; filters restyled with More filters `<details>`; toolbar; results toolbar; table classes, Status badges, local date parsing and Closes-soon badge, skeleton rows, indeterminate bar, empty state, pagination styling (section 11). URL logic, effects, `selectCase` unchanged. |
| `frontend/components/ChatPanel.tsx` | Classes for column, messages, answers (serif), "Answer" label, Sources row, feedback icons, pills with selected state (internal helper props), streaming block (live region on status only, draft `aria-hidden`), presets row, composer, trust line; reduced-motion scroll behaviour (8.6). Event handling, `runTurn`, send rules, effects unchanged. |
| `frontend/components/CitationPanel.tsx` | Layout and classes (section 9), "Source {n}", dl styling, passage box, button-styled link, scrim below xl, focus-on-open, Escape, focus restore, focus cycling below xl. |
| `frontend/components/KnowledgeBase.tsx` | Badge portal to `#kb-status-slot` (new UI state `slot`), header, Alerts, complete state as plain text, `<details>` styling, upload card, skeleton, date format (section 10). Requests, polling, `REASONS`, conditions unchanged. |
| `frontend/components/AppShell.tsx` (new) | Rail, top bar, nav drawer, recent chats (`GET /chats` after user, refetch on pathname), New chat, Log out, skip link, grid and scroll containers (section 3). |
| `frontend/components/ui/Button.tsx`, `Badge.tsx`, `Alert.tsx`, `Skeleton.tsx`, `Spinner.tsx`, `icons.tsx`, `BrandLogo.tsx`, `format.ts` (new) | Primitives and helpers (sections 2.4, 3.5, 4). |
| `frontend/public/rogers-logo.png` | Not an engineering task: founder supplies. Fallback text renders until then. |
| `frontend/lib/*` | No change. |

Build order: globals + layout -> ui primitives -> AppShell + BrandLogo -> login -> home -> chat page -> ChatPanel -> CitationPanel -> KnowledgeBase -> cases -> `--color-*: initial` sweep -> contrast and reduced-motion pass.
