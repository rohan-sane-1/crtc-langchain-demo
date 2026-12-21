"use client";

import { useEffect, useState } from "react";
import { AddFileButton } from "@/components/AddFileButton";
import { Badge, type Tone } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { fmtDateTime, fullDateTime } from "@/components/ui/format";
import { CheckIcon, ChevronRightIcon, ExternalLinkIcon } from "@/components/ui/icons";
import { Skeleton } from "@/components/ui/Skeleton";
import { Spinner } from "@/components/ui/Spinner";
import type { DocItem } from "@/lib/api";
import type { CoverageState } from "@/lib/coverage-state";
import { REASONS } from "@/lib/reasons";
import { safeHref } from "@/lib/safe-url";
import { fmt, type CaseSync } from "@/lib/use-case-sync";

export const COVERAGE_HEADING_ID = "coverage-heading";

/** A closed list of documents. `count` is shown on the right; `total` drives "…and N more not shown". */
function DocList({
  title,
  count,
  total,
  items,
  showReason = true,
  tone = "neutral",
  add,
}: {
  title: string;
  count?: number;
  total: number;
  items: DocItem[];
  showReason?: boolean;
  tone?: Tone;
  /** Offer "Add file" on each row (documents a person can download from the CRTC site). */
  add?: { sync: CaseSync; disabled: boolean };
}) {
  return (
    <details className="group border-t border-line">
      <summary className="grid h-10 cursor-pointer list-none grid-cols-[16px_1fr_auto] items-center gap-2 text-meta [&::-webkit-details-marker]:hidden">
        <ChevronRightIcon className="text-ink-3 transition-transform duration-150 ease-standard group-open:rotate-90" />
        <span className="font-medium text-ink">{title}</span>
        {count !== undefined ? (
          tone === "neutral" ? (
            <span className="tabular-nums text-ink-2">{fmt(count)}</span>
          ) : (
            <Badge tone={tone} className="tabular-nums">
              {fmt(count)}
            </Badge>
          )
        ) : (
          <span />
        )}
      </summary>
      <ul className="pb-2 pl-6">
        {items.map((d, i) => {
          const href = safeHref(d.url);
          return (
            <li
              key={d.id ?? `${d.url}-${i}`}
              className={`border-t border-line py-2 first:border-0 ${add ? "flex items-start gap-2" : ""}`}
            >
              <div className={add ? "min-w-0 flex-1" : ""}>
                {/* upstream text: rendered as plain text nodes only */}
                <div className="text-meta text-ink">
                  {href ? (
                    <a
                      href={href}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 hover:underline"
                    >
                      {d.title ?? "Untitled"}
                      <ExternalLinkIcon size={12} className="shrink-0 text-ink-3" />
                    </a>
                  ) : (
                    <span>{d.title ?? "Untitled"}</span>
                  )}
                  {d.filer ? <span className="text-ink-3"> · {d.filer}</span> : null}
                </div>
                {showReason || d.reason || d.note ? (
                  <div className="text-caption text-ink-3">
                    {d.reason || !d.note ? (
                      <>
                        {REASONS[d.reason_code] ?? d.reason ?? "No reason recorded."}
                        {d.reason ? <span className="text-ink-3"> ({d.reason})</span> : null}
                      </>
                    ) : (
                      d.note
                    )}
                  </div>
                ) : null}
              </div>
              {add ? <AddFileButton doc={d} sync={add.sync} disabled={add.disabled} /> : null}
            </li>
          );
        })}
        {total > items.length ? (
          <li className="border-t border-line py-2 text-caption text-ink-3">
            …and {fmt(total - items.length)} more not shown.
          </li>
        ) : null}
      </ul>
    </details>
  );
}

const time24 = (iso: string) =>
  new Date(iso).toLocaleTimeString("en-CA", {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });

function MetaLine({ sync, st }: { sync: CaseSync; st: CoverageState }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 30_000);
    return () => clearInterval(t);
  }, []);
  const last = sync.coverage?.last_synced_at;
  const e = sync.ensure;
  let next = "";
  if (st.deferred && e.phase === "ok" && e.retryAfter) {
    const left = e.retryAfter - (now - e.at.getTime()) / 1000;
    if (left > 0) next = ` · Next automatic sync ${left < 60 ? "in under a minute" : `in ${Math.ceil(left / 60)} min`}`;
  }
  const p = sync.status?.progress;
  const warnings = sync.status?.last_result?.warnings ?? [];
  if (!last && !st.running && st.kind !== "syncFailed" && st.kind !== "listingFailed") return null;
  return (
    <>
      <div className="mt-4 flex items-center justify-between gap-2 text-caption text-ink-3">
        {st.running ? (
          <span className="flex items-center gap-2">
            <Spinner />
            Syncing now…
          </span>
        ) : last ? (
          <span title={fullDateTime(last)}>
            Last synced {fmtDateTime(last)}, {time24(last)}
            {next}
          </span>
        ) : (
          <span />
        )}
        {!st.busy && last ? (
          <Button
            variant="ghost"
            size="sm"
            className="-mr-3"
            onClick={() => void sync.start()}
            disabled={sync.starting}
          >
            Sync again
          </Button>
        ) : null}
      </div>
      {st.kind === "syncFailed" ? (
        <p className="mt-2 text-meta text-danger">
          The last sync failed{p?.error ? `: ${p.error}` : ""}. Documents already searchable are unaffected.
        </p>
      ) : st.kind === "listingFailed" ? (
        <p className="mt-2 text-meta text-danger">Copilot couldn&apos;t get the list from the CRTC site.</p>
      ) : null}
      {warnings.length ? (
        <details className="mt-2 text-caption text-ink-3">
          <summary className="cursor-pointer">Notes from the last sync</summary>
          <ul className="mt-1 list-disc pl-4">
            {warnings.map((w, i) => (
              <li key={i}>{w}</li>
            ))}
          </ul>
        </details>
      ) : null}
    </>
  );
}

/** Coverage section: one figure, the reasons behind the gap, and when it last synced. */
export function Coverage({ sync, st, first }: { sync: CaseSync; st: CoverageState; first: boolean }) {
  const c = sync.coverage;
  const sum = sync.uploadSummary;

  // "+N" after an add that made documents searchable; it stays 8 s.
  const [plus, setPlus] = useState(0);
  useEffect(() => {
    if (!sum || sum.delta <= 0) return;
    setPlus(sum.delta);
    const t = setTimeout(() => setPlus(0), 8000);
    return () => clearTimeout(t);
  }, [sum]);

  const f = st.figure;
  const figureClass = `mt-2 font-serif font-semibold tabular-nums text-ink ${first ? "text-page" : "text-title"}`;

  let body;
  if (st.kind === "loading") {
    body = <Skeleton className="mt-2 h-7 w-32" />;
  } else if (st.kind === "firstListing") {
    body = <p className="mt-2 text-ui text-ink-2">Listing the documents on the CRTC site…</p>;
  } else if (st.kind === "firstIngesting" && st.ingest) {
    body = (
      <>
        <p className={figureClass}>
          {fmt(st.ingest.done)} of {fmt(st.ingest.total)}
        </p>
        <p className="text-ui text-ink-2">documents synced so far.</p>
        <div className="mt-3 h-[3px] w-full bg-sunken" aria-hidden="true">
          <div
            className="h-full bg-ink transition-[width] duration-150 ease-standard"
            style={{
              width: `${Math.min(100, (st.ingest.done / st.ingest.total) * 100)}%`,
            }}
          />
        </div>
      </>
    );
  } else if (f) {
    const missing = Math.max(0, f.record - f.searchable);
    body = (
      <>
        <p className={`${figureClass} flex flex-wrap items-center gap-x-2`}>
          <span
            key={st.running ? "live" : `${f.searchable}/${f.record}`}
            className={`inline-flex items-center gap-1.5 motion-safe:animate-fade-in ${f.all ? "text-success" : ""}`}
          >
            {f.all ? <CheckIcon size={20} className="shrink-0" /> : null}
            {f.all ? `All ${fmt(f.record)}` : `${fmt(f.searchable)} of ${fmt(f.record)}`}
          </span>
          {!f.all && !st.running ? (
            <Badge tone={st.unreadable > 0 ? "danger" : "warning"} dot className="font-sans">
              Incomplete
            </Badge>
          ) : null}
          {plus > 0 ? (
            <span aria-hidden="true" className="ml-2 font-sans text-meta font-semibold text-success">
              +{fmt(plus)}
            </span>
          ) : null}
        </p>
        <p className="text-ui text-ink-2">
          {f.all ? "documents on the public record are searchable." : "documents are searchable."}
        </p>
        <div
          className="mt-3 flex h-1.5 w-full gap-0.5 overflow-hidden rounded-full"
          role="img"
          aria-label={`${fmt(f.searchable)} searchable, ${fmt(missing)} missing`}
        >
          <div
            className="h-full rounded-full bg-success transition-[width] duration-150 ease-standard"
            style={{
              width: `${f.record ? (f.searchable / f.record) * 100 : 0}%`,
            }}
          />
          {missing > 0 ? (
            <div className={`h-full flex-1 rounded-full ${st.unreadable > 0 ? "bg-danger" : "bg-warning"}`} />
          ) : null}
        </div>
        {missing > 0 && !st.running ? (
          <p className="mt-2 text-caption text-warning">
            {fmt(missing)} {missing === 1 ? "document isn’t" : "documents aren’t"} searchable yet, so answers can&apos;t
            cite {missing === 1 ? "it" : "them"}.
          </p>
        ) : null}
      </>
    );
  } else if (c?.record_state === "empty") {
    body = (
      <p className="mt-2 text-ui text-ink-2">
        Nothing has been filed yet. Copilot syncs this case each time you open the chat.
      </p>
    );
  } else if (c?.record_state === "not_synced") {
    body = (
      <>
        <p className="mt-2 text-ui text-ink-2">Not synced yet.</p>
        {st.kind === "never" && !st.busy ? (
          <Button
            variant="secondary"
            size="sm"
            className="mt-3"
            onClick={() => void sync.start()}
            disabled={sync.starting}
          >
            Sync now
          </Button>
        ) : null}
      </>
    );
  } else {
    body = <p className="mt-2 text-ui text-ink-2">Couldn&apos;t load this case&apos;s documents.</p>;
  }

  const rows = c
    ? [
        {
          title: "On the CRTC site",
          count: st.download,
          items: c.blocked,
          tone: "warning" as Tone,
          add: true,
        },
        {
          title: "Couldn't be read",
          count: st.unreadable,
          items: c.failed,
          tone: "danger" as Tone,
          add: false,
        },
        {
          title: "Waiting to sync",
          count: st.waiting,
          items: c.pending_docs,
          tone: "neutral" as Tone,
          add: false,
        },
        {
          title: "Not supported",
          count: st.unsupported,
          items: st.skippedDocs,
          tone: "neutral" as Tone,
          add: false,
        },
      ].filter((r) => r.count > 0)
    : [];
  const hasEmbedded = !!c && c.embedded_docs.length > 0;

  return (
    <>
      <h2 id={COVERAGE_HEADING_ID} tabIndex={-1} className="text-ui font-semibold text-ink">
        Coverage
      </h2>
      {body}
      {rows.length || hasEmbedded ? (
        <div className="mt-4">
          {rows.map((r) => (
            <DocList
              key={r.title}
              title={r.title}
              count={r.count}
              total={r.count}
              items={r.items}
              tone={r.tone}
              add={r.add ? { sync, disabled: st.busy } : undefined}
            />
          ))}
          {hasEmbedded ? (
            <DocList
              title="Searchable documents"
              total={c.counts.embedded}
              items={c.embedded_docs}
              showReason={false}
            />
          ) : null}
        </div>
      ) : null}
      <MetaLine sync={sync} st={st} />
    </>
  );
}
