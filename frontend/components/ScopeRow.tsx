"use client";

import { useEffect, useRef, useState } from "react";
import { Skeleton } from "@/components/ui/Skeleton";
import { Spinner } from "@/components/ui/Spinner";
import { coverageState, type CoverageState } from "@/lib/coverage-state";
import { fmt, type CaseSync } from "@/lib/use-case-sync";

/** Sentence pieces: plain text, the one figure, or text hidden below sm so the short version still reads. */
type Seg = string | { fig: string } | { more: string };
type Rule = "line" | "warning" | "danger";
type Action = { label: string; run: () => void; staysWhileBusy?: boolean };

const RULES: Record<Rule, string> = { line: "border-line", warning: "border-warning", danger: "border-danger" };

const segText = (segs: Seg[]) => segs.map((s) => (typeof s === "string" ? s : "fig" in s ? s.fig : s.more)).join("");

function figureText(st: CoverageState): string | null {
  const f = st.figure;
  if (!f) return null;
  return f.all ? `all ${fmt(f.record)}` : `${fmt(f.searchable)} of ${fmt(f.record)}`;
}

function model(
  sync: CaseSync,
  st: CoverageState,
  onGetMissing: (el: HTMLElement | null) => void,
  getBtn: () => HTMLElement | null,
): { rule: Rule; segs: Seg[]; action?: Action } {
  const fig = figureText(st);
  const known: Seg[] = fig ? [" Answers can see ", { fig }, "."] : [];
  const record = " on this case's public record";
  const retryStart: Action = { label: "Try again", run: () => void sync.start() };

  switch (st.kind) {
    case "firstListing":
      return { rule: "line", segs: ["Syncing this case's public record.", { more: " You can ask now." }] };
    case "firstIngesting":
      return {
        rule: "line",
        segs: [
          "Syncing: ",
          { fig: `${fmt(st.ingest?.done ?? 0)} of ${fmt(st.ingest?.total ?? 0)}` },
          " documents so far.",
          { more: " You can ask now." },
        ],
      };
    case "never":
      return {
        rule: "line",
        segs: ["Copilot hasn't synced this case yet", { more: ", so answers have nothing to cite" }, "."],
        action: { label: "Sync now", run: () => void sync.start() },
      };
    case "empty":
      return { rule: "line", segs: ["Nothing has been filed on this case's public record yet."] };
    case "complete":
      return {
        rule: "line",
        segs: ["Answers can see all ", { fig: fmt(st.record) }, " documents", { more: record }, "."],
      };
    case "download":
      return {
        rule: "warning",
        segs: [
          "Answers can see ",
          { fig: `${fmt(st.searchable)} of ${fmt(st.record)}` },
          " documents",
          { more: record },
          ".",
          { more: " The rest are on the CRTC site." },
        ],
        action: { label: "Add them to search", run: () => onGetMissing(getBtn()), staysWhileBusy: true },
      };
    case "unreadable":
      return {
        rule: "danger",
        segs: ["Answers can see ", { fig: `${fmt(st.searchable)} of ${fmt(st.record)}` }, " documents.", { more: " Copilot couldn't read the rest." }],
        action: { label: "Sync again", run: () => void sync.start() },
      };
    case "waiting":
      return {
        rule: "line",
        segs: ["Answers can see ", { fig: `${fmt(st.searchable)} of ${fmt(st.record)}` }, " documents.", { more: " The rest are waiting to sync." }],
      };
    case "unsupported":
      return {
        rule: "line",
        segs: [
          "Answers can see ",
          { fig: `${fmt(st.searchable)} of ${fmt(st.record)}` },
          " documents.",
          { more: " The rest are file types Copilot doesn't support." },
        ],
      };
    case "scannedPages":
      return {
        rule: "line",
        segs: ["Answers can see all ", { fig: fmt(st.record) }, " documents", { more: ", but some scanned pages couldn't be read" }, "."],
      };
    case "partial":
      return { rule: "line", segs: ["Answers can see ", { fig: `${fmt(st.searchable)} of ${fmt(st.record)}` }, " documents", { more: record }, "."] };
    case "syncFailed":
      return { rule: "danger", segs: ["The last sync failed, so new filings may be missing.", ...known], action: retryStart };
    case "listingFailed":
      return {
        rule: "danger",
        segs: ["Copilot couldn't get this case's list from the CRTC site", { more: ", so new filings may be missing" }, ".", ...known],
        action: retryStart,
      };
    case "ensureError":
      return fig
        ? {
            rule: "danger",
            segs: ["Copilot couldn't look for new filings", { more: ", so some may be missing" }, ".", ...known],
            action: { label: "Try again", run: () => void sync.retryEnsure() },
          }
        : {
            rule: "danger",
            segs: ["Copilot couldn't load this case's documents.", { more: " Answers may have nothing to cite." }],
            action: { label: "Try again", run: () => void sync.retryEnsure() },
          };
    default:
      return { rule: "line", segs: [] };
  }
}

/** First row of the composer's sticky block: one sentence about what answers can see. Never dismissed. */
export function ScopeRow({
  sync,
  onGetMissing,
}: {
  sync: CaseSync;
  onGetMissing: (el: HTMLElement | null) => void;
}) {
  const st = coverageState(sync);
  const actionBtn = useRef<HTMLButtonElement>(null);
  const m = model(sync, st, onGetMissing, () => actionBtn.current);
  const text = segText(m.segs);

  // Announce real changes only: the sentence at the moment the state changes, never number ticks.
  const textRef = useRef(text);
  textRef.current = text;
  const [live, setLive] = useState("");
  const signature = `${st.kind}|${st.running}|${st.adding}`;
  useEffect(() => {
    if (st.kind !== "loading") setLive(textRef.current);
  }, [signature, st.kind]);

  const action = m.action && (!st.busy || m.action.staysWhileBusy) ? m.action : undefined;
  const spinning = st.busy || st.kind === "firstListing" || st.kind === "firstIngesting";

  return (
    <div
      className={`mb-3 flex flex-wrap items-baseline gap-x-3 gap-y-1 border-l-2 py-0.5 pl-3 ${
        RULES[st.kind === "loading" ? "line" : m.rule]
      }`}
    >
      <div role="status" className="sr-only">
        {live}
      </div>
      {st.kind === "loading" ? (
        <Skeleton className="h-4 w-72 max-w-full" />
      ) : (
        <p aria-hidden="true" className="text-meta text-ink">
          {m.segs.map((s, i) =>
            typeof s === "string" ? (
              s
            ) : "fig" in s ? (
              <strong key={i} className="font-semibold tabular-nums">
                {s.fig}
              </strong>
            ) : (
              <span key={i} className="max-sm:hidden">
                {s.more}
              </span>
            ),
          )}
          {spinning ? <Spinner className="ml-1 align-[-2px]" /> : null}
        </p>
      )}
      {action ? (
        <button
          ref={actionBtn}
          type="button"
          onClick={action.run}
          disabled={sync.starting}
          className="inline-flex min-h-6 items-center text-meta font-semibold text-ink underline decoration-line-strong underline-offset-2 hover:decoration-ink disabled:cursor-not-allowed disabled:text-ink-3"
        >
          {action.label}
        </button>
      ) : null}
      {sync.error ? (
        <p role="alert" className="w-full text-meta text-danger">
          Couldn&apos;t start a sync. {sync.error}
        </p>
      ) : null}
    </div>
  );
}
