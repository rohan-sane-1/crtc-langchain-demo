# 004: Chat coverage / missing-documents cleanup: editorial direction

Date: 2026-11-30. Decided by the founder.

Context: the first build of the sync UX (docs/design/kb-sync-spec.md) felt "funky" to the founder
(upload block, layout/spacing). Product brief `docs/product/kb-cleanup-brief.md`; three designers
ran two rounds (`docs/design/round1-*.md`, `round2-*.md`); synthesis `docs/design/round3-synthesis.md`.

Choice: **editorial's "calm and always present" direction** on top of the structure all three agreed:
- Scope row as the first row of the sticky composer card: one sentence with a 2 px left rule
  (amber = the user can fix it, red = our failure, hairline = complete/syncing), no icon, no fill,
  never dismissed; "Get the missing documents" link.
- Header: bordered button with a state word (Incomplete / Complete / Syncing / Sync failed), no number.
- Panel: Get the missing documents first when anything is fixable (Step 1: case number + Copy +
  "Open CRTC public proceedings" -> https://applications.crtc.gc.ca/portail-portal/eng/listes-lists/public-proceedings/18
  in a new tab, user searches there (the page has no search URL parameter: founder tested);
  Step 2: Choose files / drop anywhere on the panel), then Coverage, then About this case.
- Count shown exactly twice; upload results report the change (+N).

Rejected: craft's emphatic icon + "The rest are missing" with no header status; delight's
one-time pulse. Earlier defaults kept: the opening chat turn stops showing sync progress; the
per-document lists are collapsed by default.
