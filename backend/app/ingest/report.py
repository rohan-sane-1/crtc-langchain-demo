"""The Part F ingestion report: what is in the knowledge base, what is not, and whether the books
balance. Pure SQL aggregates (no per-document queries), so it is cheap enough to run after every
scheduled refresh.

Per case: files (rows that count as documents), embedded, needs-OCR, unsupported, failed, blocked,
skipped, pending. ``needs_ocr`` and ``unsupported`` are overlays on the status counts, not extra
buckets: ``needs_ocr`` also counts embedded documents with scanned pages nobody could read, and
``unsupported`` is the part of ``skipped`` that no installed tool can read.

Integrity problems (the CLI exits 1 on any of them) are things that are wrong, not things that are
merely unreadable: a ZIP whose member rows do not add up, an ``internal_error``, a case whose record
lists interventions but has no filings (the listing silently lost them), and rows stuck ``pending``
for more than a day. Blocked, unsupported and needs-OCR documents are reported, never alarms.

Problem strings and everything else a webhook could carry are counts only; titles and URLs appear
only in the optional per-document detail.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Text, and_, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.ingest import tools
from app.ingest.pipeline import INGEST_REVISION
from app.ingest.status import counted_filter, split_reason
from app.models import Case, Chunk, Document, DocumentStatus

OCR_CODES = ("needs_ocr", "ocr_limit", "ocr_empty", "ocr_failed")
UNSUPPORTED_CODES = ("unsupported_type", "needs_libreoffice")
LOW_CONFIDENCE = 60.0
PENDING_STALE = timedelta(hours=24)
INTERVENTIONS_PATH = "/listes-lists/interventions/"
DETAIL_CAP = 500  # per case


def _code():
    return func.lower(func.trim(func.split_part(func.coalesce(Document.error, ""), ":", 1)))


def _pct(part: int, whole: int) -> float | None:
    return round(100.0 * part / whole, 1) if whole else None


async def build_report(
    session: AsyncSession, notice: str | None = None, *, details: bool = False
) -> dict[str, Any]:
    """Build the report for every case that has document rows (or just `notice`)."""
    now = datetime.now(UTC)
    D = Document
    code = _code()
    counted = counted_filter()
    embedded = D.status == DocumentStatus.embedded
    needs_ocr = or_(
        and_(D.status.in_((DocumentStatus.failed, DocumentStatus.skipped)), code.in_(OCR_CODES)),
        and_(embedded, D.pages_needing_ocr > 0),
    )

    case_q = select(Case.id, Case.notice_number, Case.last_synced_at)
    if notice is not None:
        case_q = case_q.where(Case.notice_number == notice)
    cases = {r.id: r for r in (await session.execute(case_q)).all()}

    def scoped(q):
        return q.where(D.case_id.in_(cases)) if notice is not None else q

    agg = await session.execute(
        scoped(
            select(
                D.case_id,
                func.count().label("files"),
                func.count().filter(embedded).label("embedded"),
                func.count().filter(D.status == DocumentStatus.failed).label("failed"),
                func.count().filter(D.status == DocumentStatus.blocked).label("blocked"),
                func.count().filter(D.status == DocumentStatus.skipped).label("skipped"),
                func.count().filter(D.status == DocumentStatus.pending).label("pending"),
                func.count().filter(needs_ocr).label("needs_ocr"),
                func.count()
                .filter(and_(D.status == DocumentStatus.skipped, code.in_(UNSUPPORTED_CODES)))
                .label("unsupported"),
                func.count().filter(and_(embedded, D.pages_needing_ocr > 0)).label("incomplete"),
                func.count().filter(code == "internal_error").label("internal_errors"),
                func.coalesce(func.sum(D.n_segments).filter(embedded), 0).label("segments"),
                func.count().filter(and_(embedded, D.numbering == "source")).label("source_numbered"),
                func.count()
                .filter(and_(embedded, D.ocr_confidence < LOW_CONFIDENCE))
                .label("low_confidence"),
            )
            .where(counted)
            .group_by(D.case_id)
        )
    )
    rows = {r.case_id: r for r in agg.all()}

    reasons: dict[Any, dict[str, int]] = {}
    for case_id, status, err, n in (
        await session.execute(
            scoped(
                select(D.case_id, D.status, D.error, func.count())
                .where(counted, D.status != DocumentStatus.embedded)
                .group_by(D.case_id, D.status, D.error)
            )
        )
    ).all():
        key = f"{status.value}:{split_reason(err)}"
        by = reasons.setdefault(case_id, {})
        by[key] = by.get(key, 0) + n

    chunk_stats = {
        r.case_id: r
        for r in (
            await session.execute(
                scoped_chunks(
                    select(
                        Chunk.case_id,
                        func.count().label("n"),
                        func.count().filter(Chunk.source.in_(("ocr", "mixed"))).label("ocr"),
                    ).group_by(Chunk.case_id),
                    cases,
                    notice,
                )
            )
        ).all()
    }

    parent = aliased(Document)
    child = aliased(Document)
    zip_q = (
        select(parent.case_id, parent.id, parent.expected_members, func.count(child.id).label("actual"))
        .select_from(parent)
        .outerjoin(child, child.parent_id == parent.id)
        .where(parent.expected_members.is_not(None), parent.status == DocumentStatus.embedded)
        .group_by(parent.case_id, parent.id, parent.expected_members)
    )
    if notice is not None:
        zip_q = zip_q.where(parent.case_id.in_(cases))
    zips: dict[Any, list[dict]] = {}
    for case_id, doc_id, expected, actual in (await session.execute(zip_q)).all():
        zips.setdefault(case_id, []).append(
            {"document_id": str(doc_id), "expected": expected, "actual": actual,
             "ok": expected == actual}
        )

    # Documents still on an older ingest revision (a revision bump not yet followed by a re-chunk of
    # their case): valid and searchable, but not reconciled. A warning, never an integrity problem.
    stale_rev_q = (
        select(D.case_id, func.count())
        .where(
            D.status == DocumentStatus.embedded,
            or_(
                and_(
                    D.kind != "archive",
                    D.expected_members.is_(None),
                    D.ingest_revision.is_distinct_from(INGEST_REVISION),
                ),
                and_(D.kind == "archive", D.expected_members.is_(None)),
            ),
        )
        .group_by(D.case_id)
    )
    if notice is not None:
        stale_rev_q = stale_rev_q.where(D.case_id.in_(cases))
    stale_rev = dict((await session.execute(stale_rev_q)).all())

    # Pending for over a day: the sync that should have finished it did not.
    stale_q = (
        select(D.case_id, func.count())
        .select_from(D)
        .join(Case, Case.id == D.case_id)
        .where(
            D.status == DocumentStatus.pending,
            func.coalesce(D.attempted_at, Case.last_synced_at) < now - PENDING_STALE,
        )
        .group_by(D.case_id)
    )
    if notice is not None:
        stale_q = stale_q.where(D.case_id.in_(cases))
    stale_pending = dict((await session.execute(stale_q)).all())

    out_cases: list[dict[str, Any]] = []
    for case_id, r in rows.items():
        case = cases.get(case_id)
        if case is None:
            continue
        z = zips.get(case_id, [])
        cs = chunk_stats.get(case_id)
        entry: dict[str, Any] = {
            "notice_number": case.notice_number,
            "last_synced_at": case.last_synced_at.isoformat() if case.last_synced_at else None,
            "files": r.files,
            "embedded": r.embedded,
            "needs_ocr": r.needs_ocr,
            "unsupported": r.unsupported,
            "failed": r.failed,
            "blocked": r.blocked,
            "skipped": r.skipped,
            "pending": r.pending,
            "incomplete": r.incomplete,
            "internal_errors": r.internal_errors,
            "stale_pending": stale_pending.get(case_id, 0),
            "segments": int(r.segments),
            "stale_revision": stale_rev.get(case_id, 0),
            "pct_docs_source_numbered": _pct(r.source_numbered, r.embedded),
            "pct_chunks_ocr": _pct(cs.ocr, cs.n) if cs else None,
            "low_confidence_docs": r.low_confidence,
            "zip": {
                "containers": len(z),
                "ok": sum(1 for x in z if x["ok"]),
                "mismatches": [x for x in z if not x["ok"]],
            },
            "reasons": reasons.get(case_id, {}),
        }
        out_cases.append(entry)
    out_cases.sort(key=lambda c: c["notice_number"])

    if details:
        await _attach_details(session, out_cases, cases, counted)

    # Cases whose record lists interventions but that have no filing rows at all (audit finding F1).
    has_filing = (
        select(D.id).where(D.case_id == Case.id, D.kind == "filing").exists()
    )
    f1_q = select(Case.notice_number).where(
        Case.last_synced_at.is_not(None),
        cast(Case.document_links, Text).contains(INTERVENTIONS_PATH),
        ~has_filing,
    )
    if notice is not None:
        f1_q = f1_q.where(Case.notice_number == notice)
    no_filings = sorted((await session.scalars(f1_q)).all())

    ocr, office = tools.ocr_status(), tools.libreoffice_status()
    totals = {
        k: sum(c[k] for c in out_cases)
        for k in (
            "files", "embedded", "needs_ocr", "unsupported", "failed", "blocked", "skipped",
            "pending", "incomplete", "internal_errors", "stale_pending", "segments",
            "stale_revision",
        )
    }
    totals["cases"] = len(out_cases)
    totals["zip_containers"] = sum(c["zip"]["containers"] for c in out_cases)
    totals["zip_mismatches"] = sum(len(c["zip"]["mismatches"]) for c in out_cases)
    report = {
        "generated_at": now.isoformat(),
        "cases": out_cases,
        "totals": totals,
        "interventions_without_filings": no_filings,
        "tools": {
            "ocr": _tool(ocr),
            "libreoffice": _tool(office),
            "warnings": tools.ocr_warnings(),
        },
    }
    report["warnings"] = warnings(report)
    report["integrity_problems"] = integrity_problems(report)
    return report


def scoped_chunks(q, cases, notice):
    return q.where(Chunk.case_id.in_(cases)) if notice is not None else q


def _tool(st: dict) -> dict[str, Any]:
    return {
        "available": bool(st["available"]),
        "path": st["path"] or None,
        "version": st["version"],
        "langs": st.get("langs", []),
        "reason": st["reason"],
    }


async def _attach_details(session, out_cases, cases, counted) -> None:
    """Every non-embedded document with its reason (titles and URLs: not for logs or webhooks)."""
    ids = {c.notice_number: cid for cid, c in cases.items()}
    for entry in out_cases:
        q = (
            select(Document.title, Document.source_url, Document.status, Document.error, Document.note)
            .where(Document.case_id == ids[entry["notice_number"]], counted)
            .where(
                or_(
                    Document.status != DocumentStatus.embedded,
                    Document.pages_needing_ocr > 0,
                )
            )
            .order_by(Document.status, Document.title)
            .limit(DETAIL_CAP)
        )
        entry["non_embedded"] = [
            {"title": t, "url": u if u.startswith("https://") else None,
             "status": st.value, "reason": e, "note": n}
            for t, u, st, e, n in (await session.execute(q)).all()
        ]


def _stale_text(n: int) -> str:
    return (
        f"{n} document{'s' if n != 1 else ''} on ingest revision < {INGEST_REVISION} "
        "(not re-chunked yet; the weekly 'all' run or a sync will update them)"
    )


def warnings(report: dict[str, Any]) -> list[str]:
    """Things worth knowing that are not wrong (never make the CLI exit 1)."""
    out: list[str] = []
    for c in report["cases"]:
        if c["stale_revision"]:
            out.append(f"{c['notice_number']}: {_stale_text(c['stale_revision'])}")
    total = report["totals"]["stale_revision"]
    if total:
        out.insert(0, _stale_text(total))
    return out


def integrity_problems(report: dict[str, Any]) -> list[str]:
    """Human-readable problems (counts and notice numbers only). Empty list = healthy."""
    problems: list[str] = []
    for c in report["cases"]:
        n = c["notice_number"]
        for m in c["zip"]["mismatches"]:
            problems.append(
                f"{n}: ZIP reconciliation MISMATCH (archive lists {m['expected']} files, "
                f"{m['actual']} rows stored)"
            )
        if c["internal_errors"]:
            problems.append(f"{n}: {c['internal_errors']} document(s) failed with internal_error")
        if c["stale_pending"]:
            problems.append(f"{n}: {c['stale_pending']} document(s) pending for over 24 hours")
    for n in report["interventions_without_filings"]:
        problems.append(f"{n}: record links interventions but no filings were stored")
    return problems


# --------------------------------------------------------------------------- human output


def format_report(report: dict[str, Any]) -> str:
    """Plain-text table. No titles or URLs (it is appended to log files)."""
    lines = [f"Ingestion report {report['generated_at']}"]
    t = report["totals"]
    lines.append(
        f"{t['cases']} case(s): {t['files']} files, {t['embedded']} embedded, "
        f"{t['needs_ocr']} need OCR, {t['unsupported']} unsupported, {t['failed']} failed, "
        f"{t['blocked']} blocked, {t['skipped']} skipped, {t['pending']} pending; "
        f"{t['segments']} segments; ZIPs {t['zip_containers'] - t['zip_mismatches']}/"
        f"{t['zip_containers']} reconcile"
    )
    tl = report["tools"]
    for name in ("ocr", "libreoffice"):
        st = tl[name]
        what = f"v{st['version']} at {st['path']}" if st["available"] else f"MISSING ({st['reason']})"
        lines.append(f"tool {name}: {what}")
    for w in tl["warnings"]:
        lines.append(f"warning: {w}")
    for w in report.get("warnings", []):
        lines.append(f"WARNING: {w}")
    lines.append("")
    head = (
        f"{'notice':<14}{'files':>6}{'emb':>6}{'ocr':>5}{'unsup':>6}{'fail':>6}{'blkd':>6}"
        f"{'skip':>6}{'pend':>6}{'segs':>8}{'%src':>6}{'%ocr':>6}  zip"
    )
    lines.append(head)
    for c in report["cases"]:
        z = c["zip"]
        zs = f"{z['ok']}/{z['containers']}" if z["containers"] else "-"
        if z["mismatches"]:
            zs += " MISMATCH"
        lines.append(
            f"{c['notice_number']:<14}{c['files']:>6}{c['embedded']:>6}{c['needs_ocr']:>5}"
            f"{c['unsupported']:>6}{c['failed']:>6}{c['blocked']:>6}{c['skipped']:>6}"
            f"{c['pending']:>6}{_segs(c):>8}{_fmt(c['pct_docs_source_numbered']):>6}"
            f"{_fmt(c['pct_chunks_ocr']):>6}  {zs}"
        )
    problems = report["integrity_problems"]
    lines.append("")
    if problems:
        lines.append(f"INTEGRITY PROBLEMS ({len(problems)}):")
        lines.extend(f"  - {p}" for p in problems)
    else:
        lines.append("Integrity: OK")
    return "\n".join(lines)


def _segs(c: dict[str, Any]) -> str:
    """Segment count; a case still on an old revision has none recorded, which is not zero."""
    return "stale" if c["segments"] == 0 and c.get("stale_revision") else str(c["segments"])


def _fmt(v: float | None) -> str:
    return "-" if v is None else f"{v:.0f}"
