# Request to the CRTC for automated access (draft, not used)

> **Not part of this project.** Decided 2026-12-01: we are not contacting the CRTC. Nothing in the
> app depends on this request: the app works fully without it, and blocked documents are shown as
> "On the CRTC site" with a link. Kept for reference only.

Send this to the CRTC web team (the contact on crtc.gc.ca, or the address in the site's
"Contact us" page). Edit the bracketed parts first. Keep their reply: the app's
`KB_ROBOTS_EXCEPTIONS` setting should only be filled in once you have it in writing.


---

**Subject:** Request for permitted automated access to public proceeding documents

Hello,

I am building a small research tool that lets people ask questions about the public record of a
CRTC proceeding and read answers with citations back to the filed documents. It only reads documents
the CRTC already publishes for public viewing, one proceeding at a time, and it links back to your
site as the source.

Today the tool reads what your robots.txt allows (the filings listing and the `TransferToWeb`
archives). The filed documents themselves, under `applications.crtc.gc.ca/DocWebBroker/`, are
disallowed by robots.txt, and pages on `crtc.gc.ca` are behind a managed challenge, so I cannot
retrieve them automatically. I would like to do this properly, with your permission, rather than work around either control.

Could you tell me whether any of these is possible?

1. A bulk export, feed or API for the documents of a proceeding, or
2. Permission for my client to fetch `/DocWebBroker/OpenDocument.aspx` for public filings, and
3. If the challenge is what blocks it, an allowlist entry for my client on your side.

How the client behaves (so you can judge the load and verify it in your logs):

* User-Agent: `crtc-copilot/0.1 (personal research tool; polite client; 1 req/5s)`. It never
  disguises itself as a browser.
* At most one request every 5 seconds, from one place: [your IP address / hosting provider].
* HTTPS only, restricted to `*.crtc.gc.ca`, each document fetched once and only again when it changes.
* On a 403, 429 or challenge it stops asking and records the document as unavailable.
* Retrieved documents are shown only to signed-in users of the tool (as cited excerpts and a download of
  that same file), are not published publicly, and are not used to train models.

Contact: [your name], [your email].

Thank you,
[your name]
