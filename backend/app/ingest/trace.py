"""One LangSmith span per document a sync works on: what happened to it, and why.

The span (``ingest_document``) is a child of the ``sync_case_knowledge_base`` span, so it adds
runs to an existing trace, not new traces. It is posted once, after the document's work is done
and its row holds the outcome, so every tag is known up front:

* ``document``, ``case:<notice>``, ``doc_status:<embedded|failed|skipped|blocked|pending>``
* ``reason:<code>`` for anything not embedded (``ocr_empty``, ``fetch_blocked``, ...)
* ``changed`` when the status differs from before the sync

A ``failed`` document is posted as an errored run, so LangSmith's error filters find it. Blocked
and skipped documents are not errors. An expanded archive's span lists its members' outcomes.

No document text is sent: title, filer, URL, type and counts only. Nothing here may break a sync:
every failure is logged and swallowed. A no-op when tracing is off (there is no parent run).
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from langsmith.run_helpers import get_current_run_tree
from langsmith.run_trees import RunTree
from sqlalchemy import select

from app.config import get_settings
from app.ingest.status import split_reason
from app.models import Case, Document, DocumentStatus

log = logging.getLogger(__name__)

MEMBER_LIST_CAP = 50  # members listed per archive span; the counts are always exact


@dataclass
class DocTracer:
    parent: RunTree
    notice: str | None
    session_factory: Any

    @classmethod
    async def start(cls, session_factory, case_id: uuid.UUID) -> "DocTracer | None":
        """The tracer for one sync, or None when there is nothing to attach spans to."""
        if not get_settings().kb_trace_documents:
            return None
        parent = get_current_run_tree()
        if parent is None:
            return None
        try:
            async with session_factory() as s:
                notice = await s.scalar(select(Case.notice_number).where(Case.id == case_id))
        except Exception as e:  # noqa: BLE001  (tracing must never break a sync)
            log.warning("document tracing off for this sync (%s)", type(e).__name__)
            return None
        return cls(parent=parent, notice=notice, session_factory=session_factory)

    async def emit(self, doc: Document, started: datetime) -> None:
        """Post the span for `doc` (as loaded before its work: its status is the 'before')."""
        try:
            async with self.session_factory() as s:
                row = await s.get(Document, doc.id)
                members = (
                    list(await s.scalars(select(Document).where(Document.parent_id == doc.id)))
                    if row is not None
                    and (row.kind == "archive" or row.expected_members is not None)
                    else []
                )
            if row is None:
                return
            inputs, outputs, tags, metadata, error = describe(row, doc.status, members, self.notice)
            child = self.parent.create_child(
                name="ingest_document",
                run_type="tool",
                inputs=inputs,
                start_time=started,
                tags=tags,
                extra={"metadata": metadata},
            )
            child.end(outputs=outputs, error=error, end_time=datetime.now(UTC))
            child.post()
        except Exception as e:  # noqa: BLE001  (observability must never break a sync)
            log.warning("document span not sent (%s)", type(e).__name__)


def describe(
    row: Document, before: DocumentStatus | None, members: list[Document], notice: str | None
) -> tuple[dict, dict, list[str], dict, str | None]:
    """The span's inputs, outputs, tags, metadata and error for one document row."""
    status = row.status.value
    code = None if row.status == DocumentStatus.embedded else split_reason(row.error)
    prev = before.value if before is not None else None
    changed = prev != status

    inputs = {
        "document_id": str(row.id),
        "title": row.title,
        "filer": row.filer,
        "kind": row.kind,
        "source_url": row.source_url,
        "member_path": row.member_path,
        "filed_date": row.filed_date.isoformat() if row.filed_date else None,
        "previous_status": prev,
    }
    outputs: dict[str, Any] = {
        "status": status,
        "reason_code": code,
        "reason": row.error,
        "note": row.note,
        "detected_type": row.detected_type,
        "bytes": row.bytes,
        "n_segments": row.n_segments,
        "ocr_pages": row.ocr_pages,
        "pages_needing_ocr": row.pages_needing_ocr,
        "ocr_confidence": row.ocr_confidence,
    }
    if members:
        counts: dict[str, int] = {}
        for m in members:
            counts[m.status.value] = counts.get(m.status.value, 0) + 1
        not_embedded = [m for m in members if m.status != DocumentStatus.embedded]
        outputs["members"] = {
            "expected": row.expected_members,
            "counts": counts,
            "not_embedded": [
                {
                    "title": m.title,
                    "member_path": m.member_path,
                    "status": m.status.value,
                    "reason_code": split_reason(m.error),
                }
                for m in not_embedded[:MEMBER_LIST_CAP]
            ],
            "not_embedded_truncated": len(not_embedded) > MEMBER_LIST_CAP,
        }

    tags = ["document", f"doc_status:{status}"]
    if notice:
        tags.append(f"case:{notice}")
    if code:
        tags.append(f"reason:{code}")
    if changed:
        tags.append("changed")
    if members and any(m.status != DocumentStatus.embedded for m in members):
        tags.append("members_incomplete")

    metadata = {
        "case_id": str(row.case_id),
        "notice_number": notice,
        "document_id": str(row.id),
        "doc_kind": row.kind,
        "doc_status": status,
        "previous_status": prev,
        "status_change": f"{prev}->{status}" if changed else None,
        "reason_code": code,
        "detected_type": row.detected_type,
    }
    error = (row.error or "failed") if row.status == DocumentStatus.failed else None
    return inputs, outputs, tags, metadata, error
