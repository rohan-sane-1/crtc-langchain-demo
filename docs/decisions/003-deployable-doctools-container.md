# 003: Deployable packaging with an isolated doctools container

Date: 2026-11-27. Decided by the founder.

Context: the founder wants the app deployable with Tesseract (eng+fra) and LibreOffice, not
installed by hand on the Windows dev machine. Design: `docs/engineering/deploy-architecture.md`.

Choice:
1. **Option C**: a separate `doctools` container runs the parse worker, Tesseract and LibreOffice
   with `network_mode: none`, non-root, read-only rootfs, no secrets, memory/CPU/pids limits; the
   backend reaches it over HTTP on a Unix socket in a shared volume and still validates everything
   it returns. `KB_DOCTOOLS_SOCKET` empty = today's local mode (kept for Windows dev).
2. **LibreOffice ON in container deployments** once the no-network canary and the H1 canary ODT
   pass and a security re-review has no must-fix findings. This is the reversal decision 002
   allowed for; local non-Docker runs keep it off.

Consequences: host needs ~12-16 GB RAM; existing originals must be copied into the new volume on the
first Docker run; the Windows Task Scheduler scripts remain for non-Docker local use.
