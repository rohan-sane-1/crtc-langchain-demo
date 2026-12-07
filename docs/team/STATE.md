# Team state
Last updated: 2026-11-30

## Current workstream: chat latency + type at any time (decision 005)
Phase D (build). Plan: `docs/engineering/latency-plan.md` (M0 baseline, M1 model failover, M2 no
CRTC/blocking in a turn + opening turn removed, M3 embedder, M4 create_agent, M5 queue + Stop).
Status 2026-11-30: M0-M5 built; tech-lead, security, designer reviews done (review-latency.md,
security-review-latency.md, design/review-composer.md) and all must-fixes applied. Verified by chief
of staff: backend 728 passed / 10 skipped, ruff 63, frontend typecheck + build clean; existing
Postgres chat threads load under create_agent.
- ROOT CAUSE: Gemini key is FREE tier (20 requests/day/model); one turn = 4-12 calls. Founder
  decision pending: enable billing. Primary-model benchmark blocked until quota/billing.
- Not yet: seen in a browser; live latency after fixes not measured (quota); deepagents kept only
  for the probe's --legacy-build.

## Earlier workstream: CRTC ingestion completeness (backend)
Phase: C (plan) -> D (build). Founder approved "implement what you think" on 2026-11-27.
Decision record: `docs/decisions/001-crtc-ingestion-completeness.md` (read it first; do not reopen it).
Plan: `docs/engineering/ingestion-plan.md` (written by tech-lead).

### Decided
- robots.txt and Cloudflare are respected. No crawler, no DocWebBroker downloads (owner's hard rule).
  *Changed 2026-12-01 (decision 006): DocWebBroker files are fetched via `KB_ROBOTS_EXCEPTIONS`.
  Cloudflare is still never bypassed; robots.txt is still obeyed everywhere else.*
- Work happens in `backend/` on the existing stack: FastAPI, SQLAlchemy async + Postgres/pgvector,
  Alembic, local bge-small embeddings, sandboxed parser worker (`app/ingest/parse_worker.py`).
- All fetching goes through `app/crtc/client.py`. Never weaken its robots/HTTPS/SSRF rules.
- Tests: `cd backend && uv run pytest`. Lint: `uv run ruff check .`.

### Done (2026-11-27, verified by chief of staff: 618 passed, 8 skipped; ruff 63; report exit 0)
- M1-M5 of `docs/engineering/ingestion-plan.md`, security must-fixes H1/H2 (decision 002),
  tech-lead review fixes (`docs/engineering/review-ingestion.md`).

### Done: deployment (decision 003, `docs/engineering/deploy-architecture.md`, D1-D6 + hardening)
- Verified 2026-11-27: Windows 676 passed / 10 skipped (5.5 min); backend-test (Linux) 675 passed;
  doctools-test with real Tesseract 5.5 + LibreOffice 25.2 and canaries green; ruff 63.
- Security: `docs/engineering/security-review-deploy.md` APPROVED LibreOffice in containers;
  should-fixes applied (container hardening, doctools deadline, no default DB password,
  hide_parameters, robots-exception segment matching, FRONTEND_ORIGINS).
- Not yet: CI has not run on GitHub; Google login + chat round-trip in the containerised frontend
  untested by hand; scheduler/frontend containers hardened but not separately security-reviewed;
  no hosting target chosen; nothing committed.

### Open
- The founder's reference package (`tools/crtc_ingest/`) is not in the repo.
- Registering Windows scheduled tasks (founder approval) is moot if deployment uses containers.

## Done 2026-11-30: chat coverage cleanup (decision 004, spec `docs/design/spec.md`)
- Brief `docs/product/kb-cleanup-brief.md`; design rounds 1-2 + `round3-synthesis.md`; founder
  chose editorial "calm & always present". Built, designer-reviewed (`spec-review.md`), should-fixes
  done. Verified: typecheck + build clean. Not yet seen in a browser (needs founder Google login).

## Superseded 2026-11-29: chat sync UX (brief `docs/product/kb-sync-ux-brief.md`, spec `docs/design/kb-sync-spec.md`)
- Auto-sync visible on chat open; persistent coverage banner in chat; "Get the missing documents"
  block first in the panel with `documents_page_url` + `related_zip_links` (new CaseOut fields).
- Verified: backend 681 passed; frontend typecheck + build clean; designer review must-fixes done.
- Not yet: seen in a browser by anyone; designer should-fixes in `docs/design/kb-sync-review.md`.

## Previous workstream: UI redesign (frontend), 2026-11-26
Presentation-only redesign of frontend/. Rogers branding. Agents then: designer-craft,
designer-editorial, frontend-engineer, qa-engineer. Docs in `docs/design/`. Logo path still pending.
