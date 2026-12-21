"""Per-run context handed to every tool. The model never supplies case/user/chat ids."""

import uuid
from dataclasses import dataclass, field

from app.agent.retrieval import Hit


@dataclass
class CaseContext:
    user_id: uuid.UUID
    chat_id: uuid.UUID
    case_id: uuid.UUID
    notice_number: str
    # Citation registry for THIS run: "c3" -> Hit. Filled by the search tools, read by
    # citations.build_structured_answer. Ids are only valid within the turn that created them.
    registry: dict[str, Hit] = field(default_factory=dict)
    _keys: dict[tuple, str] = field(default_factory=dict)

    def register(self, hit: Hit) -> str:
        key = (hit.document_id, hit.para_start, hit.para_end, hit.chunk_id)
        if key not in self._keys:
            cid = f"c{len(self._keys) + 1}"
            self._keys[key] = cid
            self.registry[cid] = hit
        return self._keys[key]


def _n(v: int) -> str:
    return f"{v:,}"


def coverage_line(cov: dict, sync: dict | None = None) -> str:
    """One factual line about the knowledge base for THIS turn, built from the database coverage
    (``ingest.status.coverage``) and the in-process sync state. Only counts: no document text, so
    nothing in it can carry instructions. `sync` is ``{"running": bool, "done": int, "total": int}``."""
    sync = sync or {}
    counts = cov.get("counts") or {}
    total = int(cov.get("total_docs_on_record") or 0)
    searchable = int(cov.get("embedded") or 0)
    if not cov.get("chunks"):
        searchable = 0  # embedded rows without any chunk cannot be searched
    blocked, failed = int(counts.get("blocked") or 0), int(counts.get("failed") or 0)
    skipped, pending = int(counts.get("skipped") or 0), int(counts.get("pending") or 0)
    incomplete = int(cov.get("incomplete_count") or 0)
    running = bool(sync.get("running"))
    state = ""
    if running:
        t = int(sync.get("total") or 0)
        state = f" A sync is running ({_n(int(sync.get('done') or 0))}/{_n(t)} done)." if t else " A sync is running."

    if total == 0:
        if cov.get("record_state") == "empty":
            return (
                "Coverage now: 0 documents on record. The CRTC record was checked and this "
                "proceeding has no documents on the public record yet." + state
            )
        return (
            "Coverage now: 0 documents recorded so far; the public record has not been checked "
            "yet, so do NOT say the proceeding has no documents." + state
        )

    parts = []
    for n, label in (
        (blocked, "on the CRTC site only (public there, not downloadable by tools)"),
        (failed, "failed"),
        (skipped, "skipped"),
        (pending, "waiting to be processed"),
        (incomplete, "searchable but with scanned pages that could not be read"),
    ):
        if n:
            parts.append(f"{_n(n)} {label}")
    detail = f" ({', '.join(parts)})" if parts else ""
    head = f"Coverage now: {_n(total)} documents on record, {_n(searchable)} searchable{detail}."
    if searchable == 0:
        tail = (
            " Documents exist but none are searchable yet: say so, do not say the proceeding has no "
            "documents, and point to the \"On the CRTC site\" list in the Documents panel."
        )
    elif cov.get("complete"):
        tail = " The knowledge base is complete."
    else:
        tail = " Coverage is partial: end your answer with a Coverage note."
    return head + tail + state
