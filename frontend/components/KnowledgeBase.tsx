"use client";

import { useCallback, useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import { Button, buttonClass } from "@/components/ui/Button";
import { fmtDateTime, fullDateTime } from "@/components/ui/format";
import { ChevronRightIcon, ExternalLinkIcon, RefreshIcon, UploadIcon } from "@/components/ui/icons";
import { Skeleton } from "@/components/ui/Skeleton";
import { Spinner } from "@/components/ui/Spinner";
import { api, ApiError, uploadFile, type Coverage, type DocItem, type SyncStatus } from "@/lib/api";
import { safeHref } from "@/lib/safe-url";

const RUNNING = new Set(["queued", "listing", "ingesting"]);

// What each machine-readable reason means for the person reading it.
const REASONS: Record<string, string> = {
  robots_disallowed:
    "The site's robots.txt asks automated tools not to download this. It is listed here but its content is not searchable.",
  cloudflare_challenge:
    "The site's bot protection refused an automated request. It is not retried; the content is not searchable.",
  http_403: "The server refused the request (HTTP 403).",
  http_401: "The server requires a login (HTTP 401).",
  rate_limited_429: "The server asked us to slow down (HTTP 429); it will be tried again later.",
  needs_ocr: "A scanned document with no text layer. OCR is not supported yet.",
  unsupported_type: "A file type that is not read (only PDF, DOCX and HTML are).",
  nested_archive: "An archive inside an archive; never opened for safety.",
  duplicate_format: "Same filing as a PDF that is already included.",
  type_mismatch: "The file's contents did not match its claimed type, so it was not read.",
  unsafe_archive: "The ZIP file looked unsafe (path traversal, link, or decompression bomb) and was refused.",
  fetch_failed: "A temporary download problem; it will be retried on the next sync.",
  not_found: "The file no longer exists on the site.",
  encrypted: "Password-protected.",
  malformed: "The file is corrupt or could not be read.",
  timeout: "Reading the file took too long.",
  crashed: "The file reader crashed on this file.",
  internal_error: "An unexpected error; the other documents were not affected.",
};

function DocList({
  title,
  dot,
  items,
  total,
  open = false,
}: {
  title: string;
  dot: string;
  items: DocItem[];
  total: number;
  open?: boolean;
}) {
  if (total === 0) return null;
  return (
    <details className="group border-t border-line" open={open}>
      <summary className="flex h-10 cursor-pointer list-none items-center gap-2 [&::-webkit-details-marker]:hidden">
        <ChevronRightIcon className="shrink-0 text-ink-3 transition-transform duration-150 ease-standard group-open:rotate-90" />
        <span aria-hidden="true" className={`size-1.5 shrink-0 rounded-full ${dot}`} />
        <span className="text-meta font-medium text-ink">
          {title} <span className="tabular-nums text-ink-3">({total})</span>
        </span>
      </summary>
      <ul className="pb-2 pl-6">
        {items.map((d, i) => {
          const href = safeHref(d.url);
          return (
            <li key={`${d.url}-${i}`} className="border-t border-line py-2 first:border-0">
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
            </li>
          );
        })}
        {total > items.length ? (
          <li className="border-t border-line py-2 text-caption text-ink-3">…and {total - items.length} more not shown.</li>
        ) : null}
      </ul>
    </details>
  );
}

function Summary({ c }: { c: Coverage }) {
  const parts = [`${c.total_docs_on_record} documents on the public record`, `${c.embedded} searchable`];
  if (c.counts.blocked) parts.push(`${c.counts.blocked} need your upload`);
  if (c.counts.skipped) parts.push(`${c.counts.skipped} skipped`);
  if (c.counts.failed) parts.push(`${c.counts.failed} failed`);
  if (c.counts.pending) parts.push(`${c.counts.pending} pending`);
  return <>{parts.join(" · ")}</>;
}

export function KnowledgeBase({ caseId, sourceUrl }: { caseId: string; sourceUrl: string | null }) {
  const [status, setStatus] = useState<SyncStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [slot, setSlot] = useState<HTMLElement | null>(null);

  // UI only: the chat header owns the slot the status badge is portalled into.
  useEffect(() => {
    setSlot(document.getElementById("kb-status-slot"));
  }, []);

  const refresh = useCallback(async () => {
    try {
      setStatus(await api<SyncStatus>(`/cases/${caseId}/sync-status`));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not load sync status");
    }
  }, [caseId]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const running = status ? RUNNING.has(status.state) : false;
  useEffect(() => {
    if (!running) return;
    const t = setInterval(refresh, 2000);
    return () => clearInterval(t);
  }, [running, refresh]);

  async function start() {
    setError(null);
    setStarting(true);
    try {
      await api(`/cases/${caseId}/sync`, { method: "POST" });
      await refresh();
    } catch (e) {
      setError(
        e instanceof ApiError && e.status === 429
          ? "You have started several syncs recently. Please wait a few minutes."
          : e instanceof ApiError
            ? e.message
            : "Could not start the sync",
      );
    } finally {
      setStarting(false);
    }
  }

  async function upload(file: File | undefined) {
    if (!file) return;
    setError(null);
    setUploading(true);
    try {
      await uploadFile(`/cases/${caseId}/upload`, file);
      await refresh();
    } catch (e) {
      setError(
        e instanceof ApiError && e.status === 429
          ? "You have started several syncs or uploads recently. Please wait a few minutes."
          : e instanceof ApiError
            ? e.message
            : "Could not upload the file",
      );
    } finally {
      setUploading(false);
    }
  }

  const c = status?.coverage;
  const never = c?.record_state === "not_synced";
  const empty = c?.record_state === "empty";
  const unreadable = c ? c.counts.blocked + c.counts.failed : 0;
  const busy = running || uploading;
  const proceedingUrl = safeHref(sourceUrl);
  const p = status?.progress;

  const badge = !status ? (
    <Skeleton className="h-5 w-16" />
  ) : busy ? (
    <Badge tone="neutral">
      <Spinner />
      Syncing
    </Badge>
  ) : status.state === "error" ? (
    <Badge tone="danger" dot>
      Sync failed
    </Badge>
  ) : c?.record_state === "not_synced" ? (
    <Badge tone="neutral">Not synced</Badge>
  ) : c?.record_state === "empty" ? (
    <Badge tone="neutral">No documents</Badge>
  ) : c?.complete ? (
    <Badge tone="success" dot>
      Complete
    </Badge>
  ) : (
    <Badge tone="warning" dot>
      Incomplete
    </Badge>
  );

  return (
    <section className="space-y-4 px-5 py-5" aria-label="Knowledge base">
      {slot ? createPortal(badge, slot) : null}

      <div className="flex items-center justify-between gap-3">
        <h2 className="text-ui font-semibold">Documents for this case</h2>
        <Button variant="secondary" size="sm" onClick={start} disabled={starting || busy}>
          <RefreshIcon className={busy ? "animate-spin" : ""} />
          {busy ? "Working…" : "Sync documents"}
        </Button>
      </div>

      <div>
        <p className="text-meta text-ink-2" aria-live="polite">
          {!c ? "Loading…" : never ? "Not synced yet." : empty ? "No documents on the public record." : <Summary c={c} />}
        </p>
        {c?.last_synced_at ? (
          <p className="mt-1 text-caption text-ink-3" title={fullDateTime(c.last_synced_at)}>
            Last checked {fmtDateTime(c.last_synced_at)}
          </p>
        ) : null}
      </div>

      {running && p ? (
        <div className="space-y-2">
          {p.phase === "ingesting" && p.total > 0 ? (
            <div className="h-[3px] w-full bg-sunken" aria-hidden="true">
              <div
                className="h-full bg-ink transition-[width] duration-150 ease-standard"
                style={{ width: `${Math.min(100, (p.done / p.total) * 100)}%` }}
              />
            </div>
          ) : null}
          <p className="text-meta tabular-nums text-ink-2" aria-live="polite">
            {p.phase === "ingesting"
              ? `Reading documents: ${p.done} of ${p.total}${p.current ? ` · ${p.current}` : ""}`
              : p.phase === "listing"
                ? "Checking the public record…"
                : "Waiting to start…"}
          </p>
        </div>
      ) : null}

      {status?.state === "error" ? (
        <Alert tone="danger">
          <p>The last sync failed ({status.progress?.error ?? "unknown error"}). Documents already read are unaffected.</p>
        </Alert>
      ) : null}
      {status?.last_result?.status === "listing_failed" ? (
        <Alert tone="danger">
          <p>The CRTC public record could not be listed, so this may be out of date.</p>
        </Alert>
      ) : null}
      {status?.last_result?.warnings?.map((w, i) => (
        <Alert key={i} tone="warning" compact>
          <p>{w}</p>
        </Alert>
      ))}
      {error ? (
        <Alert tone="danger">
          <p>{error}</p>
        </Alert>
      ) : null}

      {c && empty ? (
        <Alert tone="neutral">
          <p>
            This proceeding has no documents on the public record yet. That is normal, not an error. Use “Sync
            documents” to check again later.
          </p>
        </Alert>
      ) : null}

      {c && !never && !empty ? (
        c.complete ? (
          <p className="text-meta text-ink-2">Every document on the public record is searchable.</p>
        ) : (
          <Alert tone="warning">
            <p>
              <strong>This knowledge base is incomplete.</strong> Answers can only draw on the {c.embedded} searchable
              documents; the {c.total_docs_on_record - c.embedded} listed below are not included until they are read.
            </p>
          </Alert>
        )
      ) : null}

      {!c ? (
        <div className="space-y-2" aria-hidden="true">
          <Skeleton className="h-4 w-full" />
          <Skeleton className="h-4 w-2/3" />
        </div>
      ) : null}

      {c ? (
        <>
          <div>
            <DocList title="Searchable" dot="bg-success" items={c.embedded_docs} total={c.counts.embedded} />
            <DocList title="Blocked by the site" dot="bg-warning" items={c.blocked} total={c.counts.blocked} open />
            <DocList title="Failed" dot="bg-danger" items={c.failed} total={c.counts.failed} open />
            <DocList title="Skipped" dot="bg-ink-4" items={c.skipped} total={c.counts.skipped} />
          </div>
          {unreadable > 0 || c.counts.skipped > 0 ? (
            <div className="space-y-2 rounded-md border border-line bg-sunken p-4">
              <h3 className="text-meta font-semibold text-ink">Add the documents we could not fetch</h3>
              <p className="text-meta text-ink-2">
                The CRTC site does not let automated tools download these files, but you can. Open the proceeding,
                download its documents (the ZIP of the proceeding, or individual files), then upload them here. We
                match them to the list above and read them like any other document.
              </p>
              <div className="flex flex-col items-start gap-2">
                {proceedingUrl ? (
                  <a
                    href={proceedingUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className={buttonClass("secondary", "sm")}
                  >
                    1. Open the proceeding on the CRTC site
                    <ExternalLinkIcon />
                  </a>
                ) : null}
                <label
                  className={`${buttonClass("secondary", "sm")} focus-within:outline focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-ink ${
                    busy ? "cursor-not-allowed border-line bg-sunken text-ink-3" : "cursor-pointer"
                  }`}
                >
                  <UploadIcon />
                  {uploading ? "Uploading…" : "2. Upload ZIP or files"}
                  <input
                    type="file"
                    className="sr-only"
                    accept=".zip,.pdf,.docx,.html,.htm"
                    disabled={busy}
                    onChange={(e) => {
                      upload(e.target.files?.[0]);
                      e.target.value = "";
                    }}
                  />
                </label>
              </div>
              <p className="text-caption text-ink-3">ZIP, PDF, DOCX or HTML</p>
            </div>
          ) : null}
          {status?.last_result?.status === "uploaded" ? (
            <p className="text-meta text-ink-2" aria-live="polite">
              Upload read: {status.last_result.embedded} of {status.last_result.files} files added (
              {status.last_result.matched} matched a listed document, {status.last_result.added} added as new).
              {status.last_result.rejected?.length
                ? ` ${status.last_result.rejected.length} could not be read: ${status.last_result.rejected
                    .slice(0, 5)
                    .map((r) => `${r.name} (${r.reason ?? r.status})`)
                    .join("; ")}.`
                : ""}
            </p>
          ) : null}
          {status?.last_result?.status === "upload_failed" ? (
            <Alert tone="danger">
              <p>The upload could not be read: {status.last_result.error ?? "unknown error"}</p>
            </Alert>
          ) : null}
        </>
      ) : null}
    </section>
  );
}
