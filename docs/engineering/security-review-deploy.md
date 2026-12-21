# Security re-review: container deployment and LibreOffice in doctools (review R)

Date: 2026-11-27. Reviewer: security-engineer. Scope: decision 003 / `deploy-architecture.md`
milestone R. Files: `docker-compose.yml`, `deploy/doctools.env`, `deploy/compose.env.example`,
`backend/Dockerfile`, `backend/Dockerfile.doctools`, `backend/.dockerignore`,
`backend/app/doctools/main.py`, `backend/app/ingest/doctools_client.py`, `backend/app/config.py`
(ToolSettings), `backend/app/ingest/parse.py` (hardened profile, sandbox),
`backend/tests/doctools/test_canaries.py`. I checked the running containers too, not only the files.

## Verdict

**LibreOffice in containers: APPROVED**

`KB_LIBREOFFICE_ENABLED=true` in `deploy/doctools.env` can stay. None of the findings below is a
must-fix for that switch. The should-fix items harden the backend container and the backend's
trust in doctools. Do them before a hosted or shared deployment. They do not depend on
LibreOffice being on.

The comment at `deploy/doctools.env:9-11` still says "Security review R still has to sign off".
Its owner should update it to point at this file.

## Evidence (commands run, output observed)

1. **Canaries pass:** `docker compose --profile test run --rm doctools-test uv run pytest -q -rs tests/doctools`
   gave `4 passed in 6.00s`.
2. **Negative control (my own, not in the suite):** I ran the canary ODT through the real
   `convert_legacy` inside `doctools-test`, once with `write_hardened_profile` replaced by an
   empty profile and once as shipped:
   - `unhardened requests: ['/pixel.png'] file canary in output: False http canary: False`
   - `hardened requests: [] file canary in output: False http canary: False`

   This confirms the engineer's report. A default profile fetches a linked image and the
   hardened profile stops it. The HTTP part of the canary is therefore a real test.
3. **Extra file-link vectors**, run both unhardened and hardened: a Writer section linked to a
   local `.odt`, a section using the `Text (encoded)` filter, and a Calc `table:table-source`
   linked to a local CSV. All six results were `clean`, so no local file content reached the
   output even **without** hardening (see L3).
4. **`docker inspect` of the running doctools container:**
   - `NetworkMode "none"`, `ReadonlyRootfs true`, `User 10002:10000`, `CapDrop [ALL]`, no
     CapAdd, `no-new-privileges:true`, `Privileged false`.
   - Memory 4 GiB with swap equal to memory, 2 CPUs, `PidsLimit 128`.
   - Only mount: `doctools_sock` at `/run/doctools`.
   - Environment: only the `deploy/doctools.env` keys plus image defaults. No secret.
5. **Inside doctools:**
   - `CapEff 0`, `Seccomp: 2` (Docker default profile).
   - `/tmp`, `/dev/shm` and `/dev/mqueue` are `nosuid,nodev,noexec`. `doctools-test` alone
     mounts `/tmp` exec, as designed.
   - The only writable paths are `/tmp` and `/run/doctools`.
   - `/app` and `/app/.venv` are owned by root. There is no `.env` anywhere in the image.
   - The socket is `srw-rw-rw- tools doctools`.
6. **Backend container:**
   - The `doctools_sock` mount is `RW:false`.
   - The port is bound to `127.0.0.1`.
   - `command -v soffice tesseract libreoffice` exits 127: the tools are absent, so there is no
     silent local fallback.
   - The image has no `.env`.
7. **Client and service tests on Windows:** `uv run pytest -q tests/test_doctools_client.py tests/test_doctools_service.py`
   gave `23 passed, 1 skipped`.

## Verified as sound

- **Isolation (decision 003):**
  - No network: there is only `lo`, and DNS and connects to 1.1.1.1, 8.8.8.8, the docker
    gateway, `backend` and `postgres` all fail (canary).
  - The container runs non-root with a read-only rootfs, all capabilities dropped,
    no-new-privileges and cgroup limits.
  - It holds no secrets and mounts no app volume.
  - `ToolSettings` (`config.py:23-59`) has no secret fields. `use_tool_settings_only()` runs in
    the doctools lifespan (`doctools/main.py:44-46`), so the service never builds `Settings`.
    `test_doctools_service_imports_need_no_secrets` covers this.
- **Postgres** is published on `127.0.0.1:5433` only (`docker-compose.yml:17`). Doctools has no
  route to it.
- **Images:** `.dockerignore` excludes `.env*`, `data/` and `logs/`. The Dockerfiles copy only
  `app/`, `alembic/` and `scripts/`. No `ARG` or `ENV` carries a secret. The LibreOffice version
  floor and the eng/fra checks fail the build (`Dockerfile.doctools:95-103`).
- **Service API** (`doctools/main.py`):
  - `Content-Length` and the streamed byte count are both capped (`72-86`).
  - The concurrency check comes before the body is read and returns 503 without queueing
    (`94-97`).
  - Every request gets its own temp dir.
  - Unexpected exceptions return a fixed `crashed` reply with only the exception type logged
    (`111-113`).
  - Log lines hold op, kind, byte counts, ms and outcome. They contain no `detail`, no content
    and no names.
  - `/docs` and `/openapi.json` are off.
- **Backend still distrusts doctools** (`doctools_client.py`):
  - Responses are read under a byte cap, checking both `Content-Length` and the streamed bytes
    (`162-170`).
  - Parse output goes through `parse._validate`, plus the code allowlist (`207-214`).
  - Error codes must be in `ALLOWED_CODES`, and details are stripped to ASCII and capped
    (`185-204`).
  - Converted bytes must `detect_type` as the target (`342-343`).
  - `/v1/status` is rebuilt field by field (`235-289`).
  - Retries happen only on connect errors and 503. A timeout is never retried (`171-175`).
- **Socket volume:** the backend mounts it read-only, so doctools cannot plant files that the
  backend later reads. The backend reads nothing from that volume except the socket.
- **Earlier review:**
  - H1 is closed for containers: the hardened profile, the network block (kernel-enforced), the
    version floor, exact `odf_kind` (`filetype.py:208-212`) and a canary are all in place.
  - H2 is closed (`archive.py` `max_total_entries`, `ReadBudget.entries`).
  - M1 is closed in container mode. Local Windows mode is unchanged, which is acceptable for a
    single user.
  - L1 (clamp to 10,000), L2 (bounded drain), L3 (no `which()` on Windows) and L4 (Cc/Cf
    stripped) are fixed.
  - **L5 and L6 are still open** (see below).

## Should-fix (not blocking LibreOffice)

### M1 (Medium): the backend, migrate and test containers have no hardening, and they hold every secret
- **Where:** `docker-compose.yml:27-62`. `docker inspect` of the backend shows
  `ReadonlyRootfs false`, `CapDrop []`, `SecurityOpt []`, no pids or memory limit.
- **Exploit:** this container holds `SESSION_SECRET`, the Google and LangSmith keys, the DB
  password and internet egress. It also still parses untrusted bytes: ZIP expansion,
  `detect_type`, and the PDF and HTML downloaded from CRTC before they are sent on. A bug in
  those paths, or in a dependency, runs with the default capability set (for example `NET_RAW`)
  and a writable rootfs. Making the doctools side strict does not reduce this.
- **Fix:**
  1. On `backend` and `migrate` (and on `scheduler` when D4 adds it), set `cap_drop: [ALL]`,
     `security_opt: ["no-new-privileges:true"]`, `pids_limit` and `mem_limit`.
  2. Set `read_only: true` with `tmpfs: /tmp`. The `/data` and `/app/logs` volumes stay writable.
  3. In `backend/Dockerfile:40-43`, copy `app/`, `alembic/` and `scripts/` owned by root, not
     `--chown=10001`. Code execution as `app` can then not persist by editing its own code.

### L1 (Low): a compromised doctools can make backend calls hang
- **Where:** `doctools_client.py:275-284` accepts any positive `limits` value from `/v1/status`.
  `292-293` and `303-311` use those values as the read timeout. httpx read timeouts measure the
  gap between bytes (`110-114`), not the total time.
- **Exploit:** code execution inside doctools (the accepted residual risk) reports
  `convert_timeout_s: 1e9`, or sends one byte every few seconds. Every sync thread then blocks
  for as long as it likes, and syncs and refreshes stall. The impact is availability only: no
  data and no secrets.
- **Fix:**
  1. Use `min(reported, local setting)` for each limit.
  2. Enforce a total wall-clock deadline in `_send`: track `time.monotonic()` in the
     `iter_bytes` loop and raise `timeout` once `read_timeout_s` has passed.

### L2 (Low): Postgres falls back to the password `crtc`
- **Where:** `docker-compose.yml:13,36,96` use `${POSTGRES_PASSWORD:-crtc}`.
- **Exploit:** on a shared host, any local process can reach `127.0.0.1:5433` and log in with
  the documented default.
- **Fix:** for any non-dev host, use `${POSTGRES_PASSWORD:?set POSTGRES_PASSWORD}`. Keep the
  default only in a dev override file.

### L3 (Low): the canary has no positive control for file links and covers only Writer ODT
- **Where:** `tests/doctools/test_canaries.py:140-160`.
- **Issue:** in my probes LibreOffice 25.2.3 never pulled local-file content into the output,
  even with an **empty** profile. So the `CANARY not in output` assertion cannot tell hardened
  from unhardened, and only the HTTP image assertion proves the profile works. Legacy `.doc`
  fields (INCLUDETEXT/INCLUDEPICTURE), `.xls` external references, DDE and OLE links are not
  exercised.
- **Why it is low:** doctools has no network and no secrets. Its filesystem holds only the
  image, the socket and per-request temp dirs.
- **Fix:**
  1. Add the unhardened run as a test asserting that `seen != []`, so the canary fails loudly
     if a LibreOffice upgrade makes it vacuous.
  2. Add a Calc external-reference case and a `.doc` INCLUDETEXT/INCLUDEPICTURE case.

### L4 (Low): concurrent parses inside doctools can see each other
- **Verified:** all processes share uid 10002. `ls -l /proc/1/cwd` and `/proc/1/environ` are
  readable from a second process.
- **Exploit:** a file whose link LibreOffice does follow could point at
  `file:///proc/<pid>/cwd/in.doc`, where the pids are small and guessable. It would then embed
  the other document being converted at the same time. Code execution in doctools can likewise
  read or tamper with the concurrent parse (deploy-architecture "Residual risks").
- **Impact:** most content is public CRTC filings, but uploads from allowlisted users are
  included. This is not reproduced, because no link vector worked (L3).
- **Fix, when Q4 widens the uploader set:** set `DOCTOOLS_MAX_CONCURRENCY=1` for convert, or
  run one container per job.

### L5 (Low): doctools can replace the socket with a symlink
- **Where:** doctools owns `/run/doctools` (rw). The backend connects to
  `/run/doctools/doctools.sock` (`doctools_client.py:103`), and the kernel resolves a symlink in
  the **backend's** mount namespace.
- **Impact today:** none found. The backend container has no Unix sockets: Postgres is over
  TCP and no docker.sock is mounted. Keep it that way. Never mount docker.sock or a Postgres
  Unix socket into `backend` or `scheduler`.
- **Optional fix:** `os.lstat(path)` must be `S_ISSOCK` before connecting.

### Still open from the ingestion review
- **L5 (old):** `app/db.py:8` does not set `hide_parameters=True`, so `DBAPIError` messages can
  put chunk text and URLs into logs. This now matters more, because container logs are easy to
  ship off-host.
- **L6 (old):** `client.py:206-208` still matches robots exceptions by raw string prefix,
  without normalising the path. The default is empty, so this is low.

## Open questions
- **Q1:** D4 (`scheduler`) and D5 (`frontend`) are not in `docker-compose.yml` yet. Review their
  flags when they land. The scheduler will hold the same secrets as the backend, so apply M1.
- **Q2:** the residual risk in deploy-architecture ("code execution in doctools persists until
  restart") is still accepted. Should there be a restart every N requests? That depends on the
  founder's answer to the earlier Q4 (who may upload).
- **Q3:** Docker's default seccomp profile applies. I did not test a custom profile.
