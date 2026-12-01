import type { DocItem } from "@/lib/api";
import type { CaseSync } from "@/lib/use-case-sync";

/** Skipped on purpose; mirrors backend BENIGN_SKIP_PREFIXES. */
const BENIGN_SKIP_PREFIXES = ["duplicate_format", "os_junk"];
export const isBenign = (code: string) => BENIGN_SKIP_PREFIXES.some((p) => code.startsWith(p));

export type CoverageKind =
  | "loading"
  | "ensureError"
  | "syncFailed"
  | "listingFailed"
  | "firstListing"
  | "firstIngesting"
  | "never"
  | "empty"
  | "complete"
  | "download"
  | "unreadable"
  | "waiting"
  | "unsupported"
  | "scannedPages"
  | "partial";

export type CoverageState = {
  kind: CoverageKind;
  /** Documents on the public record, minus the ones skipped on purpose. */
  record: number;
  searchable: number;
  download: number;
  unreadable: number;
  waiting: number;
  unsupported: number;
  fixable: boolean;
  firstSync: boolean;
  running: boolean;
  adding: boolean;
  /** Any sync or add in progress. */
  busy: boolean;
  hasCoverage: boolean;
  /** "12 of 1,558" exists only when coverage is known and there is a record. */
  figure: { searchable: number; record: number; all: boolean } | null;
  /** First-sync progress, when the server reports it. */
  ingest: { done: number; total: number } | null;
  deferred: boolean;
  skippedDocs: DocItem[];
};

/** The one function every coverage surface reads, so the scope row, the header button and the panel
 * cannot disagree. */
export function coverageState(sync: CaseSync): CoverageState {
  const c = sync.coverage;
  const status = sync.status;
  const running = sync.running;
  const adding = sync.uploading;

  const benign = c
    ? Object.entries(c.reasons.skipped ?? {}).reduce((n, [code, k]) => (isBenign(code) ? n + k : n), 0)
    : 0;
  const record = c ? Math.max(0, c.total_docs_on_record - benign) : 0;
  const searchable = c?.embedded ?? 0;
  const download = c?.counts.blocked ?? 0;
  const unreadable = c?.counts.failed ?? 0;
  const waiting = c?.counts.pending ?? 0;
  const unsupported = c ? Math.max(0, c.counts.skipped - benign) : 0;
  const fixable = download + unreadable > 0;
  const firstSync = running && !c?.last_synced_at;
  const never = c?.record_state === "not_synced";
  const progress = status?.progress;
  const ingest = progress?.phase === "ingesting" && progress.total > 0 ? { done: progress.done, total: progress.total } : null;

  let kind: CoverageKind;
  if (!status && sync.ensure.phase !== "error" && !sync.statusError) kind = "loading";
  else if ((sync.ensure.phase === "error" || sync.statusError) && !running) kind = "ensureError";
  else if (status?.state === "error") kind = "syncFailed";
  else if (status?.last_result?.status === "listing_failed") kind = "listingFailed";
  else if (firstSync || (never && sync.ensure.phase === "pending")) kind = ingest && firstSync ? "firstIngesting" : "firstListing";
  else if (never) kind = "never";
  else if (c?.record_state === "empty") kind = "empty";
  else if (c?.record_state === "complete") kind = "complete";
  else if (download > 0) kind = "download";
  else if (unreadable > 0) kind = "unreadable";
  else if (waiting > 0) kind = "waiting";
  else if (unsupported > 0) kind = "unsupported";
  else if ((c?.incomplete_count ?? 0) > 0) kind = "scannedPages";
  else kind = searchable < record ? "partial" : "complete";

  const showsFigure =
    !!c &&
    record > 0 &&
    (c.record_state === "partial" || c.record_state === "complete") &&
    !["loading", "firstListing", "firstIngesting", "never", "empty"].includes(kind);

  return {
    kind,
    record,
    searchable,
    download,
    unreadable,
    waiting,
    unsupported,
    fixable,
    firstSync,
    running,
    adding,
    busy: running || adding,
    hasCoverage: !!c,
    figure: showsFigure ? { searchable, record, all: searchable >= record } : null,
    ingest,
    deferred: sync.ensure.phase === "ok" && sync.ensure.state === "deferred",
    skippedDocs: (c?.skipped ?? []).filter((d) => !isBenign(d.reason_code)),
  };
}
