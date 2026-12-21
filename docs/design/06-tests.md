# 06 Test list
Run in the browser against `next dev` (frontend) with the backend if available; otherwise stub API responses in the browser tool. Compare with pre-redesign behaviour (git stash / main branch) where relevant.

## Functional regression
1. /login: logo or text fallback, Google button, error text on failure; unauthenticated / redirects to /login.
2. Home: skeleton then list (title, date), empty state "No chats yet.", error line when /chats fails; rail New chat creates and opens a chat; Log out returns to /login; email shown.
3. Chat: presets send; typing + Ask sends; Enter sends; input/presets/Ask disabled while streaming; 2000-char cap; status text, progress bar and draft stream; final answer renders; error alert on failure; auto-scroll.
4. Open turn on new chat with case: "Checking knowledge base…" and then answer.
5. Citations: numbered pills open the Source panel; fields (title, Filer, Filed, Location ¶/page, passage); Open document opens new tab rel=noopener; non-https url shows "No public link available for this document."; Close and Escape close it; focus returns; selected pill highlighted; Sources row chips open same panel; invalid-citation warning shows.
6. Feedback: Helpful/Not helpful by aria-label, disables after rating, selected state shown.
7. Knowledge base: badge in header, Sync documents / Working…, polling updates, groups open/closed defaults, blocked/failed reasons, upload panel, upload result, status stays live when drawer closed (below xl).
8. Cases: search debounce, every filter incl. More filters auto-open from URL, Closing soon toggles, Has documents, sort, per page, pagination, Clear all filters, Select attaches case and returns to chat, Back to chat, stale/error/no-results states, date shown correctly (no off-by-one).
9. No-case chat shows "Choose a CRTC proceeding for this chat" link with the same href; "Chat not found." state.
## Quality
10. Responsive at 375, 768, 1024, 1280, 1920: no horizontal page scroll, nav drawer, context drawer, source panel layering, sticky header/composer, only main scrolls.
11. Accessibility: keyboard-only pass, visible ink focus ring, skip link, aria-current, live region announces status only, axe/Lighthouse a11y >= 95, contrast, prefers-reduced-motion.
12. Visual: screenshot every screen and state; long titles, long snippets, very long answer, 0 results do not break layout.
13. `npx tsc --noEmit` and `npm run build` pass; no console errors; `pytest backend/tests` unchanged (sanity).
