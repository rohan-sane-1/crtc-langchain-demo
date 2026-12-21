"""Summarise recent crtc_chat_turn traces from LangSmith: per-turn total and, per LLM call, the
model, duration, tokens and error. Then p50/p95 of the turn totals.

    cd backend
    uv run python scripts/langsmith_latency.py --days 2 --limit 30

Reads LANGSMITH_API_KEY etc. from backend/.env (never printed). Uses Client.list_runs: in
langsmith 0.16 ``client.runs`` is the async resource (``await client.runs.query``), which is not
usable from this synchronous script.
"""

import argparse
import datetime as dt
import math
import sys
import warnings
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
warnings.filterwarnings("ignore")

from langsmith import Client


def pct(values: list[float], p: float) -> float | None:
    v = sorted(values)
    return v[min(len(v) - 1, max(0, math.ceil(p / 100 * len(v)) - 1))] if v else None


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--days", type=float, default=2)
    ap.add_argument("--limit", type=int, default=30, help="max turns per project")
    ap.add_argument("--kind", default="", help="only turn_kind (question|open|probe)")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    c = Client()
    since = dt.datetime.now(dt.UTC) - dt.timedelta(days=args.days)
    totals: list[float] = []
    over_60 = 0
    for p in c.list_projects():
        for r in c.list_runs(
            project_name=p.name, is_root=True, start_time=since,
            filter='eq(name, "crtc_chat_turn")', limit=args.limit,
        ):
            kind = (r.extra or {}).get("metadata", {}).get("turn_kind", "?")
            if args.kind and kind != args.kind:
                continue
            tot = (r.end_time - r.start_time).total_seconds() if r.end_time else -1.0
            if tot >= 0:
                totals.append(tot)
                over_60 += tot > 60
            print(f"\n{r.start_time:%m-%d %H:%M} kind={kind} total={tot:.1f}s status={r.status}")
            llms = sorted(c.list_runs(trace_id=r.trace_id, run_type="llm"), key=lambda k: k.start_time)
            for k in llms:
                d = (k.end_time - k.start_time).total_seconds() if k.end_time else -1.0
                m = (k.extra or {}).get("invocation_params", {}).get("model", "?")
                print(f"  {m:28} {d:6.1f}s in={k.prompt_tokens} out={k.completion_tokens}"
                      f" err={(k.error or '')[:80]!r}" if k.error else
                      f"  {m:28} {d:6.1f}s in={k.prompt_tokens} out={k.completion_tokens}")
    print(f"\nturns={len(totals)} total p50={pct(totals, 50)} p95={pct(totals, 95)} "
          f"max={max(totals, default=None)} over_60s={over_60}")


if __name__ == "__main__":
    main()
