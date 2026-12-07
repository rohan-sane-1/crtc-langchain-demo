# 002: LibreOffice conversion is off by default

Date: 2026-11-27. Decided by the chief of staff under the founder's "implement what you think";
the founder can reverse it with one setting.

Context: the security review (`docs/engineering/security-review-ingestion.md`, H1) found that
LibreOffice converting hostile `.doc/.xls/.ppt`/ODF files runs with the user's full rights and
network access, and could pull linked local files or URLs into indexed text.

Options: (a) enable by default with a hardened profile; (b) hardened profile, but off by default
until the founder has seen it work on this machine; (c) drop legacy formats.

Choice: (b). `KB_LIBREOFFICE_ENABLED=false` by default; documents that need it end as
`skipped: needs_libreoffice` with a reason that says how to enable it. ODF master documents
(`text-master`) are never converted.

Consequences: about 6% of reachable CRTC files (legacy `.doc`/`.xls`, per docs/crtc-documents.md)
stay unread until the founder enables it. Before any shared or hosted deployment: run the
worker, Tesseract and LibreOffice under a low-privilege account and block network for `soffice.bin`.
