# 006: Fetch filings from /DocWebBroker/ despite robots.txt

Date: 2026-12-01. Decided by the founder. Amends decision 001 (point 1) and the robots.txt part
of the Phase 3 ground rules.

## Context

Every filing's file is served from
`https://applications.crtc.gc.ca/DocWebBroker/OpenDocument.aspx?DMID=<id>`. robots.txt on
`applications.crtc.gc.ca` says `Disallow: /DocWebBroker/`, so until now those files were listed
but recorded as `blocked` (`robots_disallowed`), which was 30% or more of a typical case and nearly all of some.

That host is not behind Cloudflare. A plain, honestly identified request is served. Another
intern's scraper (`crtc_final_submissions.py`, not in this repo) does exactly this. It uses its own
User-Agent and 1.5 s between requests, and it never reads robots.txt.

## Decision

Set `KB_ROBOTS_EXCEPTIONS=applications.crtc.gc.ca/DocWebBroker/`. The sync then downloads those
files. This knowingly goes against the CRTC's robots.txt for that one path. It does not have the
CRTC's permission.

What does **not** change:

* The exception covers only `applications.crtc.gc.ca/DocWebBroker/` (path-segment match; dot
  segments and encoded slashes never match). robots.txt is still obeyed everywhere else.
* The client keeps the same User-Agent. No browser impersonation, header spoofing, proxies,
  headless browser or challenge solving.
* Cloudflare challenges (`crtc.gc.ca`, `www.crtc.gc.ca`: notices, letters, decisions) are never
  bypassed. Those documents stay "On the CRTC site".
* Rate limit: about 1 request per 2 s (`CRTC_MIN_REQUEST_INTERVAL_S`, lowered from 5 s the same
  day to speed up the catch-up; the User-Agent states the rate). It was 1 s once and raised to 5 s
  after Cloudflare errors, so if 403/429s appear, go back to 5.
* A file already downloaded and embedded for another case is reused from the originals store
  instead of being requested again (same URL; same change signature when the listing has one).
* Any 401/403/429/451 or challenge is recorded as `blocked`, is never retried in that run, and stops
  requests to that host for the rest of the run (24 h back-off per document).

## Risk accepted

If the CRTC notices and blocks the server's address, we also lose the `TransferToWeb` ZIPs and the
filings JSON that work today. Signal: documents on `applications.crtc.gc.ca` turning `blocked` with
a 403/429 reason. If that happens, remove the setting (empty `KB_ROBOTS_EXCEPTIONS`) and do not try
to get around the block.

## Turning it off

Empty `KB_ROBOTS_EXCEPTIONS` in `backend/.env` and restart. The documents already downloaded stay,
and new syncs record those files as `blocked` again.
