"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, uploadFile, type SyncStatus } from "@/lib/api";

const RUNNING = new Set(["queued", "listing", "ingesting"]);

export const UPLOAD_ACCEPT = ".zip,.pdf,.docx,.doc,.xlsx,.xls,.pptx,.html,.htm,.txt,.png,.jpg,.jpeg,.tif,.tiff";
const UPLOAD_EXTS = new Set(UPLOAD_ACCEPT.split(","));

export type EnsureResult =
  | { phase: "pending" }
  | { phase: "error"; message: string }
  | { phase: "ok"; state: string; retryAfter: number | null; at: Date };

/** What one "add files" run did. `delta` is the change in searchable documents. */
export type UploadSummary = {
  files: number;
  embedded: number;
  matched: number;
  added: number;
  delta: number;
  /** Files that were already searchable, so nothing changed for them. */
  already: string[];
  /** Set when the user chose which missing document the file is. */
  target: { id: string; title: string } | null;
  rejected: { name: string; status: string; reason: string | null }[];
  failedError: string | null;
  failedName: string | null;
  network: boolean;
  notSent: number;
  refused: string[]; // names of files with a type Copilot cannot add
};

export type UploadProgress = { name: string; index: number; total: number; targetId: string | null };

/** The missing document a single file is for, when the user chose it (no name matching). */
export type UploadTarget = { id: string; title: string };

const RATE_LIMITED = "You've synced or added files several times recently. Wait a few minutes, then try again.";
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

function message(e: unknown, fallback: string): string {
  if (e instanceof ApiError) return e.status === 429 ? RATE_LIMITED : e.message;
  return fallback;
}

/** Single source of truth for a case's sync state: the scope row, the header button and the
 * panel all read this (through coverageState), so they cannot disagree. */
export function useCaseSync(caseId: string | null | undefined) {
  const [status, setStatus] = useState<SyncStatus | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [ensure, setEnsure] = useState<EnsureResult>({ phase: "pending" });
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [uploadProgress, setUploadProgress] = useState<UploadProgress | null>(null);
  const [uploadSummary, setUploadSummary] = useState<UploadSummary | null>(null);
  const mounted = useRef(true);
  const latest = useRef<SyncStatus | null>(null);
  const pollFails = useRef(0);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const refresh = useCallback(async (): Promise<SyncStatus | null> => {
    if (!caseId) return null;
    try {
      const s = await api<SyncStatus>(`/cases/${caseId}/sync-status`);
      latest.current = s;
      pollFails.current = 0;
      if (mounted.current) {
        setStatus(s);
        setStatusError(null);
      }
      return s;
    } catch (e) {
      // One failed poll is noise: it is retried silently. Three in a row is a real problem.
      pollFails.current += 1;
      if (mounted.current && pollFails.current >= 3)
        setStatusError(e instanceof ApiError ? e.message : "Could not load sync status");
      return null;
    }
  }, [caseId]);

  const runEnsure = useCallback(async () => {
    if (!caseId) return;
    setEnsure({ phase: "pending" });
    try {
      const r = await api<{ state: string; retry_after: number | null }>(`/cases/${caseId}/ensure-fresh`, {
        method: "POST",
      });
      if (mounted.current) setEnsure({ phase: "ok", state: r.state, retryAfter: r.retry_after, at: new Date() });
    } catch (e) {
      if (mounted.current)
        setEnsure({ phase: "error", message: e instanceof ApiError ? e.message : "Could not reach the server" });
    }
    await refresh();
  }, [caseId, refresh]);

  // Opening a case looks for new filings. Idempotent and throttled server-side, so a remount is harmless.
  const ensured = useRef<string | null>(null);
  useEffect(() => {
    if (!caseId) return;
    refresh();
    if (ensured.current === caseId) return;
    ensured.current = caseId;
    runEnsure();
  }, [caseId, refresh, runEnsure]);

  const uploading = uploadProgress !== null;
  const running = (status ? RUNNING.has(status.state) : false) && !uploading;
  useEffect(() => {
    if (!running) return;
    const t = setInterval(refresh, 2000);
    return () => clearInterval(t);
  }, [running, refresh]);

  const start = useCallback(async () => {
    if (!caseId) return;
    setError(null);
    setStarting(true);
    try {
      await api(`/cases/${caseId}/sync`, { method: "POST" });
      await refresh();
    } catch (e) {
      setError(message(e, "Couldn't reach Copilot."));
    } finally {
      setStarting(false);
    }
  }, [caseId, refresh]);

  /** One POST per file, one after another. The server ingests in the background, so wait for it
   * to go idle before sending the next. */
  const upload = useCallback(
    async (list: File[], target: UploadTarget | null = null) => {
      if (!caseId || list.length === 0 || uploadProgress) return;
      if (target && list.length !== 1) return;
      const before = latest.current?.coverage.embedded ?? 0;
      const sum: UploadSummary = {
        files: 0,
        embedded: 0,
        matched: 0,
        added: 0,
        delta: 0,
        already: [],
        target,
        rejected: [],
        failedError: null,
        failedName: null,
        network: false,
        notSent: 0,
        refused: [],
      };
      const files = list.filter((f) => {
        const ext = f.name.includes(".") ? `.${f.name.split(".").pop()!.toLowerCase()}` : "";
        if (UPLOAD_EXTS.has(ext)) return true;
        sum.refused.push(f.name);
        return false;
      });
      setUploadSummary(null);
      let i = 0;
      try {
        for (; i < files.length; i++) {
          setUploadProgress({ name: files[i].name, index: i + 1, total: files.length, targetId: target?.id ?? null });
          await uploadFile(`/cases/${caseId}/upload`, files[i], target ? { document_id: target.id } : {});
          let s = await refresh();
          for (let n = 0; n < 900 && (!s || RUNNING.has(s.state)); n++) {
            await sleep(1500);
            s = await refresh();
          }
          const r = s?.last_result;
          if (r?.status === "upload_failed") {
            sum.failedError = r.error ?? "unknown error";
            sum.failedName = files[i].name;
            sum.notSent = files.length - i - 1;
            break;
          }
          if (r?.status === "uploaded") {
            sum.files += r.files ?? 0;
            sum.embedded += r.embedded ?? 0;
            sum.matched += r.matched ?? 0;
            sum.added += r.added ?? 0;
            sum.already.push(...(r.already ?? []));
            sum.rejected.push(...(r.rejected ?? []));
          }
        }
      } catch (e) {
        sum.failedError = message(e, "Couldn't reach Copilot.");
        sum.failedName = files[i]?.name ?? null;
        sum.network = !(e instanceof ApiError);
        sum.notSent = Math.max(0, files.length - i - 1);
      } finally {
        const after = await refresh();
        if (mounted.current) {
          sum.delta = Math.max(0, after ? after.coverage.embedded - before : sum.embedded);
          setUploadProgress(null);
          setUploadSummary(sum);
        }
      }
    },
    [caseId, refresh, uploadProgress],
  );

  return {
    caseId,
    status,
    coverage: status?.coverage ?? null,
    statusError,
    ensure,
    retryEnsure: runEnsure,
    running,
    uploading,
    uploadProgress,
    uploadSummary,
    starting,
    error,
    start,
    upload,
  };
}

export type CaseSync = ReturnType<typeof useCaseSync>;

export const fmt = (n: number) => n.toLocaleString("en-CA");
