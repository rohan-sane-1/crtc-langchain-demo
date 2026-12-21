# Deploy architecture: containers with Tesseract and LibreOffice

Date: 2026-11-27. Author: tech-lead (design only; no code changed). Status: proposed, needs the
founder's OK on the two decisions at the end.
Inputs: `docs/team/STATE.md`, decisions 001 and 002, `ingestion-plan.md` 1.5/1.9,
`security-review-ingestion.md` (H1, M1, Q3), `docker-compose.yml`, `backend/pyproject.toml`,
`app/config.py`, `app/ingest/{tools,parse,parse_worker}.py`, `app/main.py`, `app/jobs/refresh.py`,
`backend/scripts/*.ps1`, `frontend/package.json`.

Goal: one portable Linux container setup (Docker images + `docker compose`) that runs on any VM
or container host and under Docker Desktop on Windows, with Tesseract (`eng+fra`) and LibreOffice
available. No hosting target is chosen; section 5 lists what waits for one.

## 1. Where the tools run

| Option | What | Verdict |
|---|---|---|
| A | `tesseract` + `soffice` installed in the backend image | Simplest, but hostile bytes are parsed in the container that holds `SESSION_SECRET`, `GOOGLE_API_KEY`, the DB password and CRTC egress. Fails H1 step 2 (network block) and M1. |
| B | `doctools` container for Tesseract + LibreOffice on a Docker network with `internal: true` | No internet, but the tools can still reach `backend:8000` and `postgres:5432` on that network (SSRF from a linked ODT). Tesseract is called from the parse worker, which stays in the backend, so the worker would need a network client. |
| **C** | **`doctools` container with `network_mode: none` that runs the whole parse worker (PyMuPDF + Tesseract) and LibreOffice. The backend talks to it over HTTP on a Unix socket in a shared named volume.** | **Recommended.** |

**Why C:**
- **No network at all.** The container has only a loopback interface: no DNS, no internet, no
  route to the backend or Postgres. This is H1 step 2 enforced by the kernel rather than by a
  firewall rule we have to remember. Linked `file:///` targets only see the tools container's own
  filesystem, which holds no secrets.
- **Fixes M1 for every parser, not just LibreOffice.** MuPDF, Leptonica/Tesseract and LibreOffice
  all parse attacker bytes as a non-root user. That user has no secrets, no network, a read-only
  root filesystem, no capabilities and cgroup memory/CPU/pids limits.
- **The contract already exists.** The worker writes one JSON document to stdout, and the backend
  already treats it as untrusted (`parse._validate`). The remote mode carries the same bytes over
  a socket.
- **Boring transport.** `uvicorn --uds` and `httpx.HTTPTransport(uds=...)`, both mature. Unix
  sockets work on named volumes under Docker Desktop/WSL2. They do not work on Windows bind
  mounts, so the socket must not go on one.

**What stays the same inside doctools.** Each request still runs through `_run_sandboxed`, with
the POSIX process group, `RLIMIT_AS`, a timeout and kill on expiry. It still gets the scrubbed
env, a per-call temp dir, and a fresh hardened LibreOffice profile (`write_hardened_profile`).
`tools.py` still probes the tools and still refuses LibreOffice older than 24.8.4. The same
`KB_LIBREOFFICE_ENABLED` gate applies.

**What the backend still does in container mode** (unchanged rules):
- `_validate` on parse output, with a size cap on the response stream (`MAX_OUTPUT_BYTES`).
- Converted output: size cap (`crtc_max_document_bytes`), then `filetype.detect_type(data).type
  == target`, then a normal parse (sent back to doctools). The converted bytes are not stored.
- Doctools error codes are accepted only from an allowlist (the existing `ParseFailed` codes).
  Anything else becomes `crashed`.
- The backend image contains **no** `tesseract` and no `soffice`. Container mode can therefore
  never silently fall back to an unsandboxed local run.

### 1.1 Doctools API (internal; Unix socket only)

| Endpoint | Request | Response |
|---|---|---|
| `GET /healthz` | none | `200 {"ok":true}` (liveness only, no probes) |
| `GET /v1/status` | none | `{"ocr": ocr_status(), "libreoffice": libreoffice_status(), "limits": {parse_timeout_s, ocr_parse_timeout_s, convert_timeout_s, max_body_bytes}}` |
| `POST /v1/parse?kind=<pdf\|image\|docx\|xlsx\|pptx\|html\|text\|rtf>` | raw bytes (`application/octet-stream`) | `200` worker JSON verbatim, or `422 {"code","detail"}` from `ParseFailed` |
| `POST /v1/convert?target=<docx\|xlsx\|pptx>` | raw bytes | `200` converted bytes, or `422 {"code","detail"}` |

- Body cap is `DOCTOOLS_MAX_BODY_BYTES`, default = `CRTC_MAX_DOCUMENT_BYTES` (50 MB); larger
  bodies get `413`. Bodies are written to a per-request temp dir on a tmpfs and deleted after.
- A semaphore enforces `DOCTOOLS_MAX_CONCURRENCY` (default 2). When it is full the service
  returns `503 busy` straight away; it does not queue.
- Logs are one JSON line per request: kind/target, bytes in/out, duration, outcome code.
  Document text and file names are never logged (same rule as today).
- No auth token. Only containers that mount the `doctools_sock` volume can reach the socket, and
  there is no network path to it. That mount is the access control; we record it here instead of
  adding a token that protects nothing. Revisit this if the transport ever becomes TCP.

### 1.2 Switching between local binaries and container mode (config)

One setting chooses the mode. The seam is in three places: `parse.parse_file`,
`parse.convert_legacy` and `tools.ocr_status`/`libreoffice_status` delegate to a new
`app/ingest/doctools_client.py`. `pipeline.py` does not change.

| Setting (backend) | Default | Meaning |
|---|---|---|
| `KB_DOCTOOLS_SOCKET` | `""` | Empty = **local mode**, exactly today's behaviour: worker spawned locally (Windows Job / POSIX rlimit), tools found via `KB_TESSERACT_PATH` / `KB_SOFFICE_PATH`. Set (e.g. `/run/doctools/doctools.sock`) = **container mode**: never spawn the worker, tesseract or soffice; local tool paths are ignored, with one WARNING at startup if they are set. |
| `KB_DOCTOOLS_CONNECT_TIMEOUT_S` | `5` | Connect timeout per call. |
| `KB_DOCTOOLS_TIMEOUT_MARGIN_S` | `15` | Read timeout = doctools' own limit for that kind (from `/v1/status` `limits`) + this margin. |
| `KB_DOCTOOLS_RETRIES` | `2` | Retries with backoff **only** on connect errors and `503 busy`. Never after a request was accepted: a hostile file that timed out is not run twice. |
| `KB_DOCTOOLS_STATUS_TTL_S` | `60` | Cache time for `/v1/status`. When doctools is unreachable, the tools report `available: false, reason: "doctools unreachable"`. |

In container mode a call fails with `doctools unreachable` or `busy` after the retries run out.
That must map to a **retryable** document status, not a terminal `failed`, so the next sync picks
the document up. The backend-engineer checks this against the retry rules in `status.py`.

Doctools-side settings, from `deploy/doctools.env`, which holds no secrets:
- `DOCTOOLS_SOCKET`, `DOCTOOLS_MAX_CONCURRENCY`, `DOCTOOLS_MAX_BODY_BYTES`.
- The existing `KB_TESSERACT_PATH=/usr/bin/tesseract`, `KB_SOFFICE_PATH=/usr/bin/soffice`,
  `KB_OCR_*`, `KB_PARSE_*`, `KB_CONVERT_*`, `KB_XLSX_MAX_ROWS`.
- **`KB_LIBREOFFICE_ENABLED`.** In container mode this is decision 002's "one setting". It lives
  where LibreOffice runs, and the backend reports doctools' answer.

**Required refactor.** `tools.py` and `parse.py` call `get_settings()`, and `Settings` requires
`GOOGLE_CLIENT_ID` and `SESSION_SECRET`. Doctools must not need secrets to start. Move the tool
and limit fields into a `ToolSettings` base class with a `get_tool_settings()` function;
`Settings` inherits from it. Owner: backend-engineer.

## 2. Images

All images build `linux/amd64` (Docker Desktop on x86 Windows, and typical VMs). Every base
image and tool version is pinned by tag, and `uv` is pinned by version. The sizes below are
estimates; slice D1/D3 records the measured sizes here.

**Shared:** a `.dockerignore` excludes `.env*`, `.venv/`, `data/`, `logs/`, `node_modules/`,
`.next/` and `tests/` (except in test targets). Secrets never enter an image.

**Measured (D1, 2026-11-27, `docker images`, uncompressed):** `crtc-backend:local` **2.71 GB**,
`crtc-backend-test:local` 2.78 GB. Above the estimate below: torch is 809 MB, plus transformers
124 MB, scipy 109 MB, sympy 74 MB, pymupdf 64 MB, sklearn 48 MB in the venv; the model is ~130 MB
and its layer is duplicated by a `chown -R` (fixable by downloading as the `app` user; ~130 MB).
Build ~4.5 min cold. Host port 8000 may be taken by a local uvicorn: set `BACKEND_HOST_PORT`.

**Measured (D3, 2026-11-27):** `crtc-doctools:local` **978 MB** (Debian trixie: LibreOffice
25.2.3.2 `+deb13u12`, Tesseract 5.5.0 eng/fra/osd), `crtc-doctools-test:local` 1.56 GB. Q3:
soffice converts under `RLIMIT_AS` 512 MB (tiny doc fails at 384 MB or less; a 1.2M-cell CSV to xls
is fine at 512 MB), so the 2048 MB default needs no change. Q1: a 52 MP scanned page OCRs with a
651 MB peak process RSS inside the 1536 MB worker limit; a 67 MP page is refused cleanly
(`ocr_failed`). `/tmp` is tmpfs noexec in doctools; only `doctools-test` mounts it `exec`.

**backend** (`backend/Dockerfile`; base `python:3.13-slim-trixie`; ~1.4-1.7 GB estimated, mostly CPU torch):
1. `COPY --from=ghcr.io/astral-sh/uv:<pinned> /uv /bin/`. Set `UV_COMPILE_BYTECODE=1`,
   `UV_LINK_MODE=copy`, `UV_PYTHON_DOWNLOADS=never`.
2. `uv sync --frozen --no-dev --no-install-project` from `pyproject.toml` + `uv.lock`, using a
   build cache mount. torch comes from the `pytorch-cpu` index already in `pyproject.toml`, so
   there is no CUDA. `uv.lock` is universal, so the lock made on Windows resolves Linux wheels.
   D1 proves this.
3. **Model baked in at build:** `HF_HOME=/opt/hf`, then run
   `SentenceTransformer("BAAI/bge-small-en-v1.5")` once (~130 MB). At runtime set
   `HF_HUB_OFFLINE=1`. We chose this over a cache volume because startup needs no egress to
   Hugging Face and the image is the unit of reproducibility. Record the resolved model commit as
   an image label. The vectors in Postgres depend on it.
4. Copy `app/`, `alembic/`, `alembic.ini` and `scripts/`. Run as non-root user `app`
   (uid 10001). Create `/data` and `/app/logs` owned by 10001, so empty named volumes inherit
   that ownership.
5. `HEALTHCHECK`: `python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=3)"`
   (slim has no curl). `CMD uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1`.
   It must be one worker: rate limits and sync slots live in process (`app/ratelimit.py`).
6. Target `test`: the same image plus `uv sync --frozen` (dev group) and `tests/`.
7. The image also holds `supercronic` (pinned version + checksum, ~6 MB) for the scheduler
   service (section 3).

**doctools** (`backend/Dockerfile.doctools`; same base; ~0.8-1.0 GB):
1. `apt-get install --no-install-recommends tesseract-ocr tesseract-ocr-eng tesseract-ocr-fra
   libreoffice-writer-nogui libreoffice-calc-nogui libreoffice-impress-nogui fonts-dejavu-core
   fonts-liberation2`. Debian 13 (trixie) ships LibreOffice 25.2.3 with `+deb13uN` security
   backports and Tesseract 5.5.0, which is above the 24.8.4 floor in `tools.py`.
2. **Build fails if the tools are wrong:** a `RUN` step parses `soffice --version` and fails if
   the version is below 24.8.4. It also fails unless `tesseract --list-langs` contains both
   `eng` and `fra`.
   - Debian backports CVE fixes without changing the upstream version. The version floor is
     therefore a minimum, not a patch guarantee: **rebuild weekly** (CI, D6) to pick up
     `deb13uN` fixes.
3. Python deps come from a new `[dependency-groups] doctools` group with the same pins:
   `fastapi`, `uvicorn`, `pydantic`, `pydantic-settings`, `pymupdf`, `defusedxml`. Install it with
   `uv sync --frozen --only-group doctools`. No torch, no LangChain, no DB driver.
4. Copy `app/` (only modules reachable from `app.doctools` are imported; the test target proves
   it). Run as user `tools` (uid 10002, gid 10000).
   `CMD uvicorn app.doctools.main:app --uds /run/doctools/doctools.sock`. uvicorn chmods the
   socket 0666, and the volume is the access boundary.
5. `HEALTHCHECK`: a Python one-liner GETs `/v1/status` over the socket and requires
   `ocr.available`.
6. Target `test`: adds the dev group and `tests/`. The `[T]`/`[L]` tests run here in **local
   mode**, because this is the only image that has the binaries.

**frontend** (`frontend/Dockerfile`; `node:22-slim`, multi-stage; ~200-250 MB): needs
`output: "standalone"` in `next.config.ts` (frontend-engineer, one line).
`NEXT_PUBLIC_API_URL` and `NEXT_PUBLIC_GOOGLE_CLIENT_ID` are inlined at **build** time, so they
are build args. Neither is a secret. Runs as non-root `node` with `CMD node server.js`.

## 3. Compose (`docker-compose.yml` at the repo root, replacing today's file)

Keep the service name `postgres`, the volume `crtc_pgdata` and the project directory. The
existing local database then carries over unchanged.

| Service | Image | Networks | Mounts | Notes |
|---|---|---|---|---|
| `postgres` | `pgvector/pgvector:0.8.7-pg16` (as today) | `app` | `crtc_pgdata` | Port `127.0.0.1:5433:5432`, so non-Docker dev still works. Password from `POSTGRES_PASSWORD` in the root `.env` (interpolated), not hard-coded. |
| `migrate` | backend | `app` | none | `alembic upgrade head`, one-shot. Waits for `postgres: service_healthy`. |
| `backend` | backend | `app` (egress: CRTC, Google OAuth/Gemini, LangSmith) | `crtc_data:/data`, `doctools_sock:/run/doctools:ro` | Waits for `migrate: service_completed_successfully` and `doctools: service_healthy`. Port `127.0.0.1:8000:8000`. `REFRESH_CRON_ENABLED=false`. |
| `doctools` | doctools | **`network_mode: none`** | `doctools_sock:/run/doctools`, `tmpfs /tmp` (1 GB) | `read_only: true`, `user: 10002:10000`, `cap_drop: [ALL]`, `security_opt: [no-new-privileges:true]`, `mem_limit: 4g`, `cpus: 2`, `pids_limit: 128`. Gets only `deploy/doctools.env`: no `.env`, no secrets, nothing from the data volume. |
| `scheduler` | backend | `app` | `crtc_data:/data`, `crtc_logs:/app/logs`, `doctools_sock:/run/doctools:ro` | `supercronic /app/scripts/crontab`. Waits for `migrate`. |
| `frontend` | frontend | `app` | none | Port `127.0.0.1:3000:3000`. |
| `*-test` | test targets | as their parent | as their parent | `profiles: [test]`, so they never start on `up`. |

A connect to a Unix socket works through a `:ro` mount: it does not modify the filesystem. This is
the same well-known property that makes `docker.sock:ro` unsafe. The backend therefore mounts the
socket volume read-only, so a compromised doctools process cannot plant files where the backend
writes.

**Secrets/env.**
- `backend`, `migrate` and `scheduler` use `env_file: backend/.env` at **runtime**. Compose
  `environment:` then overrides the container-specific values: `DATABASE_URL` (host `postgres`,
  port `5432`), `DATA_DIR=/data` and `KB_DOCTOOLS_SOCKET=/run/doctools/doctools.sock`.
- The root `.env` holds only compose variables (`POSTGRES_PASSWORD`, the frontend build args).
- Both `.env` files are git-ignored and in `.dockerignore`.
- Docker/host secret stores wait for a hosting target (section 5).

**Volumes.**
- `crtc_pgdata`: existing.
- `crtc_data`: the originals store.
- `crtc_logs`: refresh logs and `alerts.log`.
- `doctools_sock`: holds only the socket.
- No model volume: the model is baked into the image.
- Named volumes, not Windows bind mounts: those are slow and cannot hold the socket.
- **One-off step on first Docker run:** copy the existing `backend/data/originals` into
  `crtc_data`. Use `docker run --rm -v crtc_data:/data -v <repo>/backend/data:/src:ro <backend>
  cp -a /src/originals /data/`. Without it, DB rows point at originals the container cannot
  find, and re-chunking from the store fails.

**Migrations** run in the `migrate` service before the API starts. An app replica never migrates
on its own boot.

**Scheduled refresh: a separate `scheduler` container, not APScheduler.** Reasons:
- The API stays stateless and restartable. A deploy or crash of the API does not kill a
  multi-hour `refresh-all`.
- The CLI path is the one that already has exit codes and alerting (`app/cli.py`,
  `app/jobs/alert.py`).
- It mirrors decision 001's Task Scheduler setup one-to-one.

How it is set up:
- `supercronic` is a cron built for containers: logs go to stdout and overlapping runs of a job
  are skipped.
- Crontab, with `TZ=America/Toronto`, matching decision 001 and plan 1.8:
  - `0 */6 * * * /app/scripts/run-refresh.sh active`
  - `0 3 * * 0 /app/scripts/run-refresh.sh all`
- `run-refresh.sh` is a POSIX port of `run-refresh.ps1`:
  - it runs `python -m app.cli refresh-all --scope X` then `report`;
  - it appends both outputs to `/app/logs/refresh-YYYY-MM-DD.log`;
  - on any non-zero exit it appends `<ts> job=run-refresh scope=X refresh_exit=N report_exit=M`
    to `/app/logs/alerts.log`;
  - it exits with the worst code.
- The Python side POSTs the counts-only webhook when `ALERT_WEBHOOK_URL` is set (unchanged), and
  supercronic logs the non-zero exit to `docker logs scheduler`.
- The Postgres advisory lock in `app/jobs/refresh.py` still guarantees one refresh at a time
  across all processes. That includes a developer who enables APScheduler by mistake.
- APScheduler stays in the code for single-process non-Docker use. The `.ps1` scripts stay for
  Windows Task Scheduler without Docker.

**Host sizing.** Postgres needs ~0.5 GB, backend ~1.5-2 GB (torch + model), scheduler ~1.5-2 GB
during a run, doctools up to 4 GB and frontend ~0.2 GB. **Plan on 4 vCPU / 12-16 GB.**
- Docker Desktop's WSL2 VM gets half the host RAM by default. On a 16 GB laptop, set
  `memory=10GB` in `.wslconfig` or lower doctools' `mem_limit`.

**What breaks first at 10x, and the trigger to revisit each:**
1. **A single backend replica.** The rate limits and sync slots live in process. Revisit before
   a second replica or a second instance.
2. **OCR throughput.** Doctools concurrency is 2 and a scanned page costs ~2-5 s. Revisit when
   the refresh logs show doctools `busy` retries, or when an `all` refresh exceeds its 23 h
   window.
3. **Embedding CPU contending with chat** on the same backend. Revisit when chat p95 rises during
   syncs. The fix is to run syncs only in the scheduler/worker container.

## 4. Milestones (thin slices)

| # | Slice | Owner | Acceptance (must be shown with command + output) |
|---|---|---|---|
| D1 | Backend image + compose (`postgres`, `migrate`, `backend`), `.dockerignore`. No tools yet, so OCR reports "not installed" honestly. | cloud-engineer | `docker compose up -d --build`: `docker compose ps` shows postgres/backend `healthy` and migrate `exited (0)`. `curl localhost:8000/health` returns ok. `docker compose run --rm backend python -m app.cli report` runs. `docker compose --profile test run --rm backend-test uv run pytest -q` passes (same skips as on Windows). Image size recorded in section 2. |
| D2 | `ToolSettings` split. `app/doctools/main.py` (API in 1.1). `app/ingest/doctools_client.py`. Mode switch (1.2). `doctools` dependency group. Retryable status mapping. | backend-engineer | Local mode unchanged: the full suite on Windows is still green. New tests use `httpx.MockTransport`, so they run on Windows: `test_container_mode_never_spawns_local_tools`; `test_doctools_output_still_validated` (a lying JSON is rejected); `test_converted_output_detect_type_mismatch_fails`; `test_unknown_error_code_becomes_crashed`; `test_no_retry_after_timeout`; `test_unreachable_doctools_is_retryable_not_failed`; `test_oversized_response_is_cut_off`. |
| D3 | Doctools image + compose wiring + `doctools-test` target. | cloud-engineer | The build fails on a deliberately bad version floor (show it once). `docker compose ps` shows doctools `healthy`. `docker compose --profile test run --rm doctools-test uv run pytest -rs tests/test_parse_ocr.py tests/test_convert.py tests/test_tools.py tests/test_parse_formats.py` runs every `[T]`/`[L]` test for real (**0 skipped**). **Network canary** `test_doctools_has_no_network`: inside doctools, `getaddrinfo("example.com")` fails, and connects to `1.1.1.1:443` and to `backend:8000` fail. **H1 step 5 canary ODT** (links `file:///tmp/canary.txt` and `http://127.0.0.1:<port>/`): canary text absent and no request received. Measure Q3 (`RLIMIT_AS` with soffice) and Q1 (OCR of large pages within the memory limit). With `KB_LIBREOFFICE_ENABLED=true` in `deploy/doctools.env`, `docker compose run --rm backend python -m app.cli report` shows OCR (eng, fra) and LibreOffice (version) both available. |
| D4 | `scheduler` service, `run-refresh.sh`, crontab. | cloud-engineer | `supercronic -test /app/scripts/crontab` passes. `docker compose run --rm scheduler /app/scripts/run-refresh.sh active` writes a dated log. With doctools stopped (forces errors), the exit is non-zero and `alerts.log` gets one line. The webhook is tested by unit test (it needs https). |
| D5 | Frontend image (`output: "standalone"`). | frontend-engineer (config), cloud-engineer (Dockerfile) | `docker compose up` shows frontend `healthy`. Login and one chat answer with a citation work against the containerised backend (manual, screenshot). |
| D6 | CI: build all images, run both test targets, weekly rebuild for Debian security updates, image scan (Trivy). No push. | cloud-engineer | A green workflow run on a PR, plus the scheduled run. |
| R | Security review of D2+D3 before LibreOffice is enabled anywhere: container flags (`docker inspect`), the canaries, the socket volume mode, the residual risks below. | security-engineer | Written review with must-fix/should-fix items. |

D1 and D2 run in parallel (no shared files). D3 needs both. D4 needs D1 and works better after
D3. R gates switching LibreOffice on.

**Residual risks (accepted until revisited):**
- **Code execution inside doctools persists until restart.** A process that gets code execution
  inside doctools can tamper with later or concurrent parses: same uid, writable `/tmp`. The
  backend's validation limits this to wrong or missing text, not secrets.
  - Trigger to revisit: untrusted uploaders beyond the allowlist (security review Q4).
  - Fix then: concurrency 1 plus a restart every N requests, or one container per job.
- **Seccomp.** Docker's default seccomp profile applies. A tighter custom profile is a later
  hardening.

## 5. Out of scope until a hosting target is chosen

- TLS and a reverse proxy, a domain, and `FRONTEND_ORIGIN`/cookie `Secure` in production.
- Managed Postgres (pgvector support, backups, PITR). Today: a volume and no backups.
  **`pg_dump` cron is the first thing to add on any real host.**
- An image registry, tags and promotion, and deploy automation.
- Secret manager versus `.env` on the host.
- Log shipping, metrics backend, uptime and dead-man alerting for the scheduler itself.
- Multiple replicas (needs a shared rate-limit store), ARM images, GPUs, cost estimates.
- If the host cannot share a volume between containers (some serverless runtimes), the Unix
  socket transport needs a replacement. TCP with a per-service network policy plus a token is
  the fallback, decided then.

## Founder decisions needed

1. **Approve option C:** a no-network `doctools` container that runs the parse worker, Tesseract
   and LibreOffice. Recommended.
2. **Turn LibreOffice on in container deployments** (`KB_LIBREOFFICE_ENABLED=true` in
   `deploy/doctools.env`) once D3's canaries pass and review R has no must-fix items. This is
   the one-setting reversal that decision 002 anticipated. Recommended. Until then, legacy files
   stay `skipped: needs_libreoffice`.
