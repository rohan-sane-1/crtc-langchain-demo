"""Knowledge-base freshness tools: a read-only check and a refresh that wraps the sync pipeline."""

import json

from langchain.tools import ToolRuntime, tool

from app.agent.context import CaseContext
from app.ingest import runner
from app.ingest.check import check_case_missing_documents
from app.ingest.status import progress_registry


@tool
async def check_kb_status(runtime: ToolRuntime[CaseContext]) -> str:
    """Read-only: compare the CRTC's live record for this case with the knowledge base.
    Reports missing documents and documents that still need (re)processing. Makes no changes.
    It does not sign the ZIP archives (no HEAD requests), so an archive that was republished with
    more files can read as up to date here; `refresh_knowledge_base` does catch that."""
    try:
        out = await check_case_missing_documents(runtime.context.case_id, runner.deps_factory())
    except Exception as e:
        return json.dumps({"status": "check_failed", "error": type(e).__name__})
    return json.dumps(out, default=str)


@tool
async def refresh_knowledge_base(runtime: ToolRuntime[CaseContext]) -> str:
    """Start downloading and indexing documents that are missing or need retrying for this case.
    Returns immediately with status "started" (or "in_progress" if a sync was already running) and
    the current progress; the work continues in the background and answers may be partial until
    it finishes. Only new or changed documents are processed."""
    case_id = runtime.context.case_id
    started = runner.start_background_sync(case_id)  # no-op if one is already running
    p = progress_registry.peek(case_id)
    return json.dumps(
        {
            "status": "started" if started else "in_progress",
            "phase": p.phase if p else "queued",
            "done": p.done if p else 0,
            "total": p.total if p else 0,
            "note": "Indexing continues in the background; answers may be partial until it finishes.",
        }
    )
