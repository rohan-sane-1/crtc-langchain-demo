# Brief: clean up document coverage and "get the missing documents" on the chat page

Date: 2026-11-29. Author: product lead. Replaces nothing: `kb-sync-ux-brief.md` was built as specified;
this brief is about how it came out. Constraint: decision 001 (never bypass robots.txt or Cloudflare).
Labels: [K] known (read in code or docs), [B] believed, [G] guessed. Nobody has seen the built UI in a
browser yet (STATE.md), so every judgement below comes from reading the code.

## The user and the moment
A regulatory analyst at Rogers (call her Priya [G: persona]) has just picked a CRTC proceeding and
opened a chat to ask "who argues what" before a deadline. She came for answers, not to manage a
document library. Today about 45% of documents across synced cases can only come from her own browser
[K: crtc-documents.md]; on some cases nearly all of them (202605809: 1,557 of 1,558 blocked) [K].

**Job:** "Tell me whether I can rely on these answers, and if I can't, give me the quickest way to fix it."

**What she needs to understand, in order:**
1. **How much of the record the answers can see.** One number, one place, always visible: "12 of 1,558".
2. **Whether that matters and whether she can fix it.** Most gaps are the site's rule, not a fault, and
   she can fill them herself. Failures are different and rarer; they should look different.
3. **How to fix it, only when she chooses to.** Open the CRTC public proceedings list with the case
   searched, download the file(s), drop them here, see the number go up.

## What is wrong today (from the code)
1. **One fact, said six times.** On a wide screen, an incomplete case states coverage in the header badge
   ("12 of 1,558 searchable", `SyncStatus.tsx`), the sticky chat banner ("Only 12 of 1,558..."), the panel
   block heading ("Get the 1,546 missing documents") and counts line (`MissingDocs.tsx`), the panel summary
   ("1,558 documents on the public record · 12 searchable · 1,540 need your upload..."), a second warning
   Alert ("This knowledge base is incomplete...") and the open "Blocked by the site (1,540)" list
   (`KnowledgeBase.tsx`). During a first sync, progress shows in four places: badge, banner, panel progress
   line and the opening chat turn's "Checking knowledge base… 34/120" (`ChatPanel.tsx`) [K]. Repetition
   reads as alarm and makes none of them the answer.
2. **Competing calls to action.** The view has two primary buttons (Ask, "Open this case's documents on
   the CRTC site"), against the house rule of one per view (03-plan-v2 §4) [K]. Around them: the banner's
   "Add missing documents", up to three ZIP buttons plus "and N more", "Choose files", "Re-check now",
   "Notice on the CRTC site", a link on every blocked row, and banner "Try again" / "Read them now" [K].
   It is not obvious which one step comes next [B].
3. **Four words for one idea.** "missing", "blocked by the site", "need your upload", "not included until
   they are read", plus "skipped" and "failed"; and "sync", "check", "read", "knowledge base" for the same
   process [K]. The heading's "missing" count (total minus searchable) includes pending documents that the
   counts line beneath it does not, so the numbers in one box can disagree [K: `facts()`].
4. **Density and layout.** A 360 px panel opens with a tinted warning box holding a reason, counts, two
   numbered steps, a ZIP list, a drop zone, file-type caption and up to six result messages, before the
   case's own title [K]. The chat column carries a sticky header plus a sticky banner above the answers
   [K]. Opening a citation covers the whole panel at xl, hiding the fix [K: `CitationPanel.tsx`].
5. **The link goes to the wrong place.** Step 1 opens the interventions list filtered to interventions
   (`dt=i`, `cases.py`) [K], and the hint promises "the ZIP of all documents", which we have not checked
   exists there [G]. The founder has now decided the destination is the public proceedings list.

## The bet
If coverage is stated once, in one vocabulary, and the fix is a single calm path with one obvious next
step, analysts will trust the honest number and some will close the gap themselves, instead of ignoring
a wall of warnings [B]. Fewer surfaces, not more copy.

## Scope (presentation only, frontend)
- One coverage statement that is always visible in the chat, plus at most one supporting place. Designers
  choose which; the brief requires that the same number never appears more than twice on screen.
- One vocabulary: pick a single word for "not searchable yet" and one for the process, and use them in
  badge, banner, panel and file lists. "X of Y documents" stays (no percentages).
- Blocked (expected, fixable by her) looks different from failed (our fault, retry) and pending (wait).
- One "get the documents" path with exactly one primary action at a time. Step 1 opens
  `https://applications.crtc.gc.ca/portail-portal/eng/listes-lists/public-proceedings/18` with the case
  searched. **The design must work in both mechanisms**, since we do not yet know which is possible:
  (a) a deep link that pre-fills the search; (b) a button that opens the page and copies the case number,
  with a visible "Copied 2026-259. Paste it into the search box." confirmation that survives the tab
  switch (she comes back to it). In (b) the case number must also be visible and selectable as text.
- Step 2 (upload) and its result stay next to step 1, and the result says how the number moved.
- Works at xl (panel) and below xl (drawer), and is not lost when a citation is open.

## Non-goals
- No new backend features beyond the link (or the case number for copying); no new endpoints or fields.
- No automated fetching, crawling, browser automation or anything else that gets past robots.txt or
  Cloudflare (decision 001). We only link; the user's own browser does the downloading.
- No changes to the agent or its answer coverage note; no new pages, modals, toasts or upload history.
- No new visual system: Rogers light theme, existing tokens and primitives (03-plan-v2).

## Success metric
By 2026-12-18, in a moderated test with 5 analysts on a built prototype covering three cases (complete,
mostly blocked, first sync): 5 of 5 say how much of the record answers use within 5 seconds of opening
the chat; 4 of 5 complete find-download-upload for a small blocked case in under 4 minutes without help,
under whichever link mechanism ships; and a screen audit finds the coverage number at most twice per view.

## Riskiest assumption and cheapest test
**Assumption [B]:** that the public proceedings page, reached with the case searched, lets a user get the
missing files in a few clicks (a per-case ZIP or a short list), so the fix is worth offering at all. If
it only offers 1,500 individual downloads, the honest design is "here is what's missing", not "fix it".
**Test (30 minutes, no code):** the founder or one analyst, in a normal browser, runs the round trip by
hand for 2026-259 and 202605809: open the page, search the case, download, note clicks, time and what the
download contains, then upload it. Record whether a URL search parameter works at the same time.

## Questions for the founder (with my recommendation)
1. Should the opening chat turn keep showing sync progress? Recommend: no, the banner owns it.
2. Should the per-document "Blocked" list stay in the panel? Recommend: collapsed by default.

## Founder answers (2026-11-29, binding)
- **Link mechanism:** the founder tested the public proceedings page: typing a search does NOT change
  the URL, so there is no deep link. The button simply opens
  https://applications.crtc.gc.ca/portail-portal/eng/listes-lists/public-proceedings/18 in a new tab
  and the user searches there. Show the case number next to it, easy to select, with a small copy
  button (convenience only). Drop the interventions-page link as the primary action.
- **What feels funky (founder):** the upload block looks off, and layout/spacing.
- **Defaults taken by the chief of staff:** the opening chat turn stops showing sync progress
  (single source: the sync surfaces); the per-document blocked list is collapsed by default.
- The founder knows the CRTC page offers the case's file(s) for download; treat the round trip as
  "open list, search case, download, come back, upload".

## Constraints for design round 2 (chief of staff, from earlier founder requirements)
1. The founder explicitly asked that an incomplete sync be made VERY clear to the user. All three
   round-1 proposals removed the chat banner and rely on a header control (+ dot). Round 2 must show
   how incompleteness is unmistakable in the CHAT column within 5 seconds without the six-fold
   repetition the brief criticises (e.g. a single calm, non-sticky but always-present line, or a
   stronger header control). "Quiet" is not acceptable here.
2. The founder explicitly asked for the upload / get-the-documents step at the TOP of the right
   panel when anything is missing. A design that puts it last does not meet the requirement.
3. Settled already: the coverage count appears at most twice per screen; one vocabulary; no
   tinted warning box; no permanent dashed drop zone; files can be dropped on the panel; the
   CRTC button opens the public proceedings list and the case number (notice_number as shown in our
   case list) sits beside it with Copy; upload results report the change, not the total; the
   related-ZIP and interventions links are removed from the main path (at most inside the closed
   "which documents" list).
