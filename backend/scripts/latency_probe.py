"""Latency probe: asks real questions over real cases through the real agent, N times each.

Drives the agent exactly like app/routes/messages.py _run_turn (same _stream_agent, _final_text,
citation validation and one repair pass), without HTTP or auth. LangSmith tracing stays as
configured in backend/.env (traces are named crtc_chat_turn, turn_kind=probe).

    cd backend
    uv run python scripts/latency_probe.py --runs 3
    uv run python scripts/latency_probe.py --model gemini-3-flash-preview --thinking-level low --fallbacks ""

--fallbacks "" benchmarks one model alone (its errors are then recorded, not hidden by failover).
Results: backend/scripts/out/probe-<timestamp>-<label>.json (git-ignored; contains answer text).
"""

import argparse
import asyncio
import json
import math
import sys
import uuid
from datetime import datetime
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

import langsmith as ls
from sqlalchemy import select

from app.agent.build import build_agent
from app.agent.checkpointer import open_checkpointer
from app.agent.citations import build_structured_answer, repair_prompt
from app.agent.context import CaseContext
from app.agent.timing import TurnTimer
from app.config import get_settings
from app.db import SessionLocal
from app.models import Case
from app.routes.messages import _final_text, _stream_agent

# (id, notice_number, question, kind)
QUESTIONS = [
    ("m59-themes", "202605535", "What are the main themes?", "overview"),
    ("m59-decision", "202605535", "What did the CRTC decide?", "decision"),
    ("m59-rogers", "202605535", "Anything that relates to Rogers?", "rogers"),
    ("m59-parties", "202605535", "Which parties filed submissions and what did each of them argue?", "positions"),
    ("m59-nope", "202605535", "What fine did the CRTC impose on Bell for breaching the Wireless Code in 2019?", "unanswerable"),
    ("unlock-decision", "2026-210", "What did the CRTC decide?", "decision"),
    ("unlock-rogers", "2026-210", "What is Rogers' position on device unlocking?", "rogers"),
    ("unlock-themes", "2026-210", "What are the main themes?", "overview"),
    ("unlock-dates", "2026-210", "What deadlines were set for parties to file comments?", "specific"),
    ("c450-decision", "202605809", "What did the CRTC decide?", "decision"),
]


def build_legacy_agent(settings, saver):
    """The agent as it was before M1 (no timeout, SDK max_retries=2, always-primary-first fallback,
    no thinking/output limits): used once to record the baseline. --legacy-build."""
    from deepagents import create_deep_agent
    from langchain.agents.middleware import ModelFallbackMiddleware
    from langchain_google_genai import ChatGoogleGenerativeAI

    from app.agent.prompts import SYSTEM_PROMPT
    from app.agent.tools.kb_sync import check_kb_status, refresh_knowledge_base
    from app.agent.tools.search import get_paragraphs, search_case_documents

    def chat(name):
        return ChatGoogleGenerativeAI(
            model=name, api_key=settings.google_api_key, temperature=0.2, max_retries=2
        )

    fb = [chat(m.strip()) for m in settings.llm_fallback_models.split(",") if m.strip()]
    return create_deep_agent(
        model=chat(settings.llm_model),
        middleware=[ModelFallbackMiddleware(*fb)] if fb else [],
        tools=[check_kb_status, refresh_knowledge_base, search_case_documents, get_paragraphs],
        system_prompt=SYSTEM_PROMPT, context_schema=CaseContext, checkpointer=saver,
        name="crtc_copilot",
    )


def pct(values: list[float], p: float) -> float | None:
    v = sorted(x for x in values if x is not None)
    if not v:
        return None
    return v[min(len(v) - 1, max(0, math.ceil(p / 100 * len(v)) - 1))]


async def one_run(agent, settings, case: Case, qid: str, question: str, kind: str) -> dict:
    ctx = CaseContext(
        user_id=uuid.uuid4(), chat_id=uuid.uuid4(), case_id=case.id, notice_number=case.notice_number
    )
    metadata = {
        "thread_id": str(ctx.chat_id), "chat_id": str(ctx.chat_id), "case_id": str(ctx.case_id),
        "notice_number": ctx.notice_number, "model": settings.llm_model, "turn_kind": "probe",
        "probe_question": qid,
    }
    tags = ["probe", f"case:{ctx.notice_number}"]
    timer = TurnTimer()
    raw_queue: asyncio.Queue = asyncio.Queue()
    queue = timer.wrap(raw_queue)
    config = {
        "callbacks": [timer],
        "configurable": {"thread_id": str(ctx.chat_id)},
        "recursion_limit": settings.agent_recursion_limit,
        "metadata": metadata,
        "tags": tags,
    }
    err = ""
    structured = None
    text = ""
    repaired = False
    try:
        async with ls.trace(
            name="crtc_chat_turn", run_type="chain", inputs={"question": question},
            metadata=metadata, tags=tags,
        ) as rt:
            payload = {"messages": [{"role": "user", "content": question}]}
            await asyncio.wait_for(_stream_agent(agent, payload, config, ctx, queue), 180)
            text = await _final_text(agent, config)
            structured = build_structured_answer(text, ctx.registry, require_citations=True)
            if not structured["citation_valid"]:
                repaired = True
                payload = {"messages": [{"role": "user", "content": repair_prompt(structured["warnings"])}]}
                await asyncio.wait_for(_stream_agent(agent, payload, config, ctx, queue), 180)
                text = await _final_text(agent, config) or text
                structured = build_structured_answer(text, ctx.registry, require_citations=True)
            rt.add_outputs({"answer": text, "citation_valid": structured["citation_valid"]})
    except Exception as e:  # noqa: BLE001 - record any failure as the run's error
        err = f"{type(e).__name__}: {str(e)[:160]}"
    s = timer.summary()
    tools = []
    while not raw_queue.empty():
        item = raw_queue.get_nowait()
        if item and item["event"] == "tool_start":
            tools.append(json.loads(item["data"])["name"])
    return {
        "qid": qid, "case": case.notice_number, "kind": kind, "error": err,
        "first_token_s": s["first_token_s"], "total_s": s["total_s"],
        "llm_calls": s["llm_calls"], "llm_errors": s["llm_errors"], "models": s["models"],
        "input_tokens": s["input_tokens"], "output_tokens": s["output_tokens"],
        "calls": [
            {"model": c.model, "s": round(c.duration_s, 2), "in": c.input_tokens,
             "out": c.output_tokens, "error": c.error}
            for c in timer.calls
        ],
        "tools": tools, "repaired": repaired,
        "citation_valid": None if structured is None else structured["citation_valid"],
        "n_citations": None if structured is None else structured["n_citations"],
        "answer_words": len(text.split()), "answer": text,
    }


def summarize(results: list[dict]) -> dict:
    ok = [r for r in results if not r["error"]]
    ft = [r["first_token_s"] for r in ok if r["first_token_s"] is not None]
    tot = [r["total_s"] for r in ok]
    cv = [r["citation_valid"] for r in ok if r["citation_valid"] is not None]
    return {
        "runs": len(results), "errors": len(results) - len(ok),
        "llm_call_errors": sum(r["llm_errors"] for r in results),
        "first_token_p50": pct(ft, 50), "first_token_p95": pct(ft, 95),
        "total_p50": pct(tot, 50), "total_p95": pct(tot, 95), "total_max": max(tot, default=None),
        "llm_calls_mean": round(sum(r["llm_calls"] for r in ok) / len(ok), 1) if ok else None,
        "citation_valid_pct": round(100 * sum(cv) / len(cv)) if cv else None,
        "answer_words_mean": round(sum(r["answer_words"] for r in ok) / len(ok)) if ok else None,
    }


async def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--runs", type=int, default=3, help="runs per question (default 3)")
    ap.add_argument("--model", help="override LLM_MODEL")
    ap.add_argument("--thinking-level", help='override LLM_THINKING_LEVEL ("" = do not send)')
    ap.add_argument("--fallbacks", help='override LLM_FALLBACK_MODELS ("" = none)')
    ap.add_argument("--only", help="comma-separated question ids (or substrings) to run")
    ap.add_argument("--legacy-build", action="store_true", help="pre-M1 agent (baseline only)")
    ap.add_argument("--label", default="", help="suffix for the output file")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    upd = {}
    if args.model:
        upd["llm_model"] = args.model
    if args.thinking_level is not None:
        upd["llm_thinking_level"] = args.thinking_level
    if args.fallbacks is not None:
        upd["llm_fallback_models"] = args.fallbacks
    settings = get_settings().model_copy(update=upd)
    qs = QUESTIONS
    if args.only:
        keys = [k.strip() for k in args.only.split(",")]
        qs = [q for q in QUESTIONS if any(k in q[0] for k in keys)]
    print(f"model={settings.llm_model} thinking={settings.llm_thinking_level!r} "
          f"fallbacks={settings.llm_fallback_models!r} runs={args.runs} questions={len(qs)}")

    results: list[dict] = []
    async with SessionLocal() as s:
        cases = {c.notice_number: c for c in await s.scalars(
            select(Case).where(Case.notice_number.in_({q[1] for q in qs})))}
    with open_checkpointer(settings.checkpointer_url) as saver:
        agent = (build_legacy_agent if args.legacy_build else build_agent)(settings, saver)
        for qid, notice, question, kind in qs:
            case = cases.get(notice)
            if case is None:
                print(f"skip {qid}: case {notice} not in DB")
                continue
            for i in range(args.runs):
                r = await one_run(agent, settings, case, qid, question, kind)
                r["run"] = i + 1
                results.append(r)
                print(f"{qid:16} #{i + 1} first={r['first_token_s']} total={r['total_s']}s "
                      f"calls={r['llm_calls']} (err {r['llm_errors']}) models={r['models']} "
                      f"cite_ok={r['citation_valid']} tools={len(r['tools'])} {r['error']}", flush=True)

    by_q = {q: summarize([r for r in results if r["qid"] == q])
            for q in dict.fromkeys(r["qid"] for r in results)}
    overall = summarize(results)
    print("\nper question:")
    for q, v in by_q.items():
        print(f"  {q:16} ft p50/p95={v['first_token_p50']}/{v['first_token_p95']} "
              f"total p50/p95={v['total_p50']}/{v['total_p95']} cite_ok={v['citation_valid_pct']}% err={v['errors']}")
    print("\noverall:", json.dumps(overall))
    out_dir = BACKEND / "scripts" / "out"
    out_dir.mkdir(exist_ok=True)
    label = args.label or settings.llm_model
    path = out_dir / f"probe-{datetime.now():%Y%m%d-%H%M%S}-{label}.json"
    path.write_text(json.dumps({
        "config": {"model": settings.llm_model, "thinking": settings.llm_thinking_level,
                   "fallbacks": settings.llm_fallback_models, "timeout_s": settings.llm_timeout_s,
                   "fallback_timeout_s": settings.llm_fallback_timeout_s, "runs": args.runs},
        "overall": overall, "by_question": by_q, "results": results,
    }, indent=1, default=str), encoding="utf-8")
    print("wrote", path)


if __name__ == "__main__":
    # psycopg's async pool in the checkpointer needs the selector loop on Windows
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
