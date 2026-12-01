# Brief: honest auto-sync + "get the missing documents" in the chat UI

Date: 2026-11-29. Founder request (verbatim intent): because we cannot extract 100% of a case's
documents automatically, (1) sync documents automatically when the user starts a chat, (2) if
anything is missing or goes wrong, make it VERY clear to the user that not all documents were
synced, (3) put the ZIP upload at the TOP of the right-side panel so users know the next step,
(4) give a direct link to the case on the CRTC site so they can download the files/ZIP easily.
Keep it quick: a small, focused change, not a redesign.

## User and problem
A regulatory analyst opens a CRTC case and asks questions. Today, about 45% of documents across
synced cases are blocked (robots.txt on `/DocWebBroker/`, Cloudflare on crtc.gc.ca); for some
cases nearly all are (202605809: 1,557 of 1,558 blocked). The only fix is the user downloading the
files in their own browser and uploading them. Today that path is easy to miss: it sits at the
bottom of the panel, and the auto-sync on open fails silently. A user can get confident-sounding
answers from a fraction of the record without realising it.

## What exists (don't rebuild)
- `frontend/components/KnowledgeBase.tsx`: right-side panel. On mount it POSTs
  `/cases/{id}/ensure-fresh` (silent on failure), polls `/sync-status`, shows a header badge
  (Complete / Incomplete / Sync failed ...), an "incomplete" warning, document lists by status,
  and at the BOTTOM a conditional box: "1. Open the proceeding on the CRTC site" (uses
  `case.source_url`, which is the notice page or an application ZIP, often NOT where the blocked
  filings are) + "2. Upload ZIP or files".
- `frontend/app/chat/[id]/page.tsx` renders the chat and the panel. `ChatPanel.tsx` is the chat.
- Backend `POST /cases/{id}/ensure-fresh` returns `state`: fresh | started | queued | running |
  deferred (+ retry_after) and counts. `POST /cases/{id}/upload` ingests a ZIP/file and matches it
  to blocked documents. `GET /cases/{id}/sync-status` returns state, progress, coverage, last_result.

## Scope
1. Auto-sync when a chat is started or opened (existing ensure-fresh), with every outcome VISIBLE:
   checking / syncing with progress / up to date / deferred ("will check again in N min") / failed.
   No silent failure.
2. Coverage banner in the CHAT column (not only the side panel), shown whenever the case is not
   complete or the sync failed: "Only X of Y documents are searchable. Answers can miss what's in
   the other Z." with an action that takes the user to the upload step. Persistent while incomplete
   (dismiss may collapse it, never hide the fact). Also shown while the first sync is running.
3. "Get the missing documents" block at the TOP of the right panel whenever anything is blocked,
   failed or skipped: step 1 a direct link to the case's documents page on the CRTC site (the
   interventions/filings list for that case, opened in the user's own browser), plus any directly
   downloadable related-document ZIPs; step 2 upload ZIP or files (drag-and-drop welcome); short
   copy explaining why (the CRTC site doesn't allow automated downloads of these files).
4. Upload progress and result stay visible near the upload control.

## Non-goals
No bypassing robots.txt/Cloudflare (decision 001). No new pages. No changes to the agent/answers
beyond what exists (answers already carry a coverage note). No redesign of the visual system:
reuse existing tokens and components (Badge, Alert, Button, buttonClass, icons).

## Success
On any incomplete case, a first-time user can say within 5 seconds of opening the chat that the
answers are based on partial documents, and can reach the CRTC documents page in one click.
