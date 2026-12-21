"""Command line helpers.

    uv run python -m app.cli sync <notice-number> [--force] [--reprocess]
    uv run python -m app.cli refresh-all [--scope chatted|active|all]
    uv run python -m app.cli report [--case NOTICE] [--json] [--details]
    uv run python -m app.cli ingest-file <notice-number> <path> [--title T] [--filer F] [--for-url URL]
    uv run python -m app.cli reconcile-uploads [--case NOTICE]

``reconcile-uploads`` moves files people added that did not land on the missing document they
are (e.g. a saved web page renamed after its title) onto that document, and removes added files
that duplicate a searchable document. Syncs and uploads do this too; this runs it now.

``ingest-file`` is the fallback for documents the site would not let us download (they show up
as ``blocked``): download the file yourself in a browser, then ingest it. It goes through the
same magic-byte type check, sandboxed parse, chunking and embedding as an automatic download.

Exit codes: ``refresh-all`` exits 1 if any case errored or could not be listed (0 when another
refresh holds the lock); ``report`` exits 1 on an integrity problem. Either one POSTs a counts-only
alert when ALERT_WEBHOOK_URL is set.
"""

import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path

from sqlalchemy import select

from app.db import SessionLocal, engine
from app.ingest.pipeline import default_deps, ingest_local_file, reconcile_uploads, sync_case_knowledge_base
from app.models import Case


async def _case_id(notice: str):
    async with SessionLocal() as s:
        case = await s.scalar(select(Case).where(Case.notice_number == notice))
    if case is None:
        raise SystemExit(f"no case with notice number {notice!r} (open the case list first)")
    return case.id


async def _main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("sync", help="sync one case's knowledge base")
    p.add_argument("notice")
    p.add_argument("--force", action="store_true")
    p.add_argument("--reprocess", action="store_true", help="re-evaluate failed/skipped documents")
    r = sub.add_parser("refresh-all", help="check + refresh every case people are chatting about")
    r.add_argument("--scope", choices=["chatted", "active", "all"], default="chatted")
    r.add_argument(
        "--only-blocked", action="store_true",
        help="only cases with blocked documents (catch-up after the CRTC grants access)",
    )
    rp = sub.add_parser("report", help="ingestion report; exits 1 on an integrity problem")
    rp.add_argument("--case", dest="notice", help="only this notice number")
    rp.add_argument("--json", action="store_true", dest="as_json")
    rp.add_argument("--details", action="store_true", help="list every non-embedded document")
    f = sub.add_parser("ingest-file", help="ingest a file you downloaded by hand")
    f.add_argument("notice")
    f.add_argument("path", type=Path)
    f.add_argument("--title")
    f.add_argument("--filer")
    f.add_argument("--for-url", help="fill an existing (e.g. blocked) document with this URL")
    rc = sub.add_parser("reconcile-uploads", help="move added files onto the missing documents they are")
    rc.add_argument("--case", dest="notice", help="only this notice number")
    args = ap.parse_args(argv)
    # Shows every request (URL without query string, status, size) and nothing else.
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    for noisy in ("httpx2", "httpx", "httpcore", "huggingface_hub", "sentence_transformers"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    try:
        if args.cmd == "refresh-all":
            from dotenv import load_dotenv

            from app.jobs.refresh import refresh_all_cases

            load_dotenv()  # LangSmith SDK reads LANGSMITH_* from the environment
            from app.jobs.alert import build_payload, send_alert
            from app.jobs.refresh import exit_code

            summary = await refresh_all_cases(args.scope, only_blocked=args.only_blocked)
            print(json.dumps(summary, indent=2, default=str))
            code = exit_code(summary)
            if code:
                await send_alert(
                    build_payload(
                        "refresh-all", args.scope, code, cases=summary.get("cases", 0),
                        errors=summary.get("errors", 0) + summary.get("listing_failures", 0),
                    )
                )
            return code
        if args.cmd == "report":
            from app.ingest.report import build_report, format_report
            from app.jobs.alert import build_payload, send_alert

            async with SessionLocal() as s:
                report = await build_report(s, args.notice, details=args.details or bool(args.notice))
            if args.as_json:
                print(json.dumps(report, indent=2, default=str))
            else:
                print(format_report(report))
            problems = len(report["integrity_problems"])
            if problems:
                await send_alert(
                    build_payload(
                        "report", "case" if args.notice else "all", 1, cases=report["totals"]["cases"],
                        integrity_problems=problems,
                    )
                )
            return 1 if problems else 0
        if args.cmd == "reconcile-uploads":
            from app.models import Document

            deps = default_deps()
            async with SessionLocal() as s:
                if args.notice:
                    ids = [await _case_id(args.notice)]
                else:
                    ids = list(
                        await s.scalars(
                            select(Document.case_id).where(Document.kind == "local_file").distinct()
                        )
                    )
            changed = {str(cid): await reconcile_uploads(cid, deps=deps) for cid in ids}
            print(json.dumps({"cases": len(ids), "changed": changed}, indent=2))
            return 0
        case_id = await _case_id(args.notice)
        deps = default_deps()
        if args.cmd == "sync":
            out = await sync_case_knowledge_base(
                case_id, deps=deps, force=args.force, reprocess=args.reprocess
            )
        else:
            out = await ingest_local_file(
                case_id,
                args.path,
                title=args.title,
                filer=args.filer,
                for_url=args.for_url,
                deps=deps,
            )
        print(json.dumps(out, indent=2, default=str))
        return 0
    finally:
        await engine.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(_main(sys.argv[1:])))
