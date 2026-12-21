"""Manual completeness audit: what does the bot think is on each case's public record?

Lists N cases the way a sync does (same polite client: robots.txt, 1 request / 5 s, no
downloads, no HEAD requests, no database writes) and writes a CSV with one row per case. Open each
row's ``check_in_browser`` link, count the documents you see, and fill in
``count_seen_in_browser``. A difference means the bot's list is incomplete (or the key is wrong).

    cd backend
    uv run python scripts/audit_listing.py --n 20 --scope open
    uv run python scripts/audit_listing.py --notices 2026-259 202605387

Output: backend/scripts/out/listing-audit-<timestamp>.csv (git-ignored).
"""

import argparse
import asyncio
import csv
import random
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from sqlalchemy import func, select

from app.crtc import records
from app.crtc.cases import documents_page_url
from app.crtc.client import CrtcClient
from app.db import SessionLocal
from app.models import Case, Document

COLUMNS = [
    "notice_number", "status", "filings_key", "listing_ok", "filings_listed", "suspect_empty",
    "zips_listed", "notices_letters_listed", "zip_members_in_kb", "source_errors",
    "check_in_browser", "count_seen_in_browser", "notes",
]


async def pick_cases(n: int, scope: str, notices: list[str], seed: int) -> list[Case]:
    async with SessionLocal() as s:
        q = select(Case).where(Case.has_documents)
        if notices:
            q = q.where(Case.notice_number.in_(notices))
        elif scope == "open":
            q = q.where(func.lower(func.trim(Case.status)) == "open")
        rows = list(await s.scalars(q.order_by(Case.notice_number)))
    if notices:
        return rows
    random.Random(seed).shuffle(rows)  # a fixed seed makes a re-run audit the same cases
    return rows[:n]


async def members_in_kb(case_id) -> int:
    async with SessionLocal() as s:
        return await s.scalar(
            select(func.count()).select_from(Document).where(
                Document.case_id == case_id, Document.kind == "archive_member"
            )
        ) or 0


async def audit(case: Case, client: CrtcClient) -> dict:
    key = records.listing_key(case.notice_number, case.document_links)
    row = {
        "notice_number": case.notice_number,
        "status": (case.status or "").strip(),
        "filings_key": key,
        "check_in_browser": (
            f"https://applications.crtc.gc.ca/portail-portal/eng/listes-lists/interventions/21"
            f"?f={quote(key, safe='-_.')}&dt=i"
        ),
        "count_seen_in_browser": "",
        "notes": f"case page: {documents_page_url(case)}",
        "zip_members_in_kb": await members_in_kb(case.id),
    }
    try:
        listing = await records.list_record_documents(case, client, sign_archives=False)
    except records.RecordListingError as e:
        return {**row, "listing_ok": False, "source_errors": str(e)[:300]}
    kinds = [d.kind for d in listing.documents]
    return {
        **row,
        "listing_ok": listing.listing_ok,
        "filings_listed": listing.filings_count,
        "suspect_empty": listing.suspect_empty_filings,
        "zips_listed": kinds.count("archive"),
        "notices_letters_listed": kinds.count("notice") + kinds.count("letter"),
        "source_errors": " | ".join(listing.source_errors)[:500],
    }


async def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--n", type=int, default=20, help="number of cases to sample")
    ap.add_argument("--scope", choices=("open", "all"), default="open")
    ap.add_argument("--notices", nargs="*", default=[], help="audit these notice numbers instead")
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args(argv)

    cases = await pick_cases(args.n, args.scope, args.notices, args.seed)
    if not cases:
        print("no matching cases with documents")
        return 1
    client = CrtcClient()
    out_dir = BACKEND / "scripts" / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"listing-audit-{datetime.now():%Y%m%d-%H%M%S}.csv"
    print(f"auditing {len(cases)} cases (about {len(cases) * 7} s at the polite request rate)")
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        for i, case in enumerate(cases, 1):
            row = await audit(case, client)
            w.writerow(row)
            f.flush()
            flag = " SUSPECT EMPTY" if row.get("suspect_empty") else ""
            print(f"[{i}/{len(cases)}] {case.notice_number}: {row.get('filings_listed', '?')} filings{flag}")
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
