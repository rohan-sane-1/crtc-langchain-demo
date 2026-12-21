"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { AddFileButton } from "@/components/AddFileButton";
import { Alert } from "@/components/ui/Alert";
import { Button, buttonClass } from "@/components/ui/Button";
import { AlertTriangleIcon, CheckIcon, ExternalLinkIcon, RefreshIcon, UploadIcon } from "@/components/ui/icons";
import { Spinner } from "@/components/ui/Spinner";
import type { CoverageState } from "@/lib/coverage-state";
import { REASONS } from "@/lib/reasons";
import { safeHref } from "@/lib/safe-url";
import { fmt, UPLOAD_ACCEPT, type CaseSync, type UploadSummary } from "@/lib/use-case-sync";

export const GET_MISSING_ID = "get-missing-docs";
const SHOWN_ROWS = 5;
const plural = (n: number, one: string, many: string) => `${fmt(n)} ${n === 1 ? one : many}`;

function Marker({ state, n }: { state: "current" | "idle" | "done"; n: number }) {
  if (state === "done")
    return (
      <span role="img" aria-label="Done" className="flex size-5 items-center justify-center text-success">
        <CheckIcon size={14} />
      </span>
    );
  return (
    <span
      className={`flex size-5 items-center justify-center rounded-sm text-caption font-semibold ${
        state === "current" ? "bg-accent text-white" : "border border-line-strong bg-canvas text-ink-3"
      }`}
    >
      {n}
    </span>
  );
}

function Step({
  marker,
  title,
  children,
}: {
  marker?: { state: "current" | "idle" | "done"; n: number };
  title: string;
  children: ReactNode;
}) {
  return (
    <li className={marker ? "grid grid-cols-[20px_1fr] gap-x-3" : ""}>
      {marker ? <Marker {...marker} /> : null}
      <div className="min-w-0">
        <p className="text-ui font-medium text-ink">{title}</p>
        {children}
      </div>
    </li>
  );
}

function AddResult({ sum, stillListed }: { sum: UploadSummary; stillListed: boolean }) {
  const notAdded = [
    ...sum.rejected.map(
      (r) => `${r.name}: ${REASONS[r.reason ?? ""] ?? r.reason ?? "Copilot couldn't add this file."}`,
    ),
    ...sum.refused.map((n) => `${n}: not a file type Copilot can add.`),
  ];
  const sent = sum.files > 0 || sum.already.length > 0;
  const failed = sum.failedError !== null;
  const nothingSendable = !sent && !failed && sum.refused.length > 0 && sum.rejected.length === 0;

  let headline: ReactNode = null;
  if (nothingSendable) {
    headline = (
      <p className="text-meta font-semibold text-ink">
        None of these files can be added. Copilot takes ZIP, PDF, Word, Excel, PowerPoint, HTML, text or images.
      </p>
    );
  } else if (sum.target && sum.delta > 0) {
    headline = (
      <p className="flex items-start gap-1.5 text-meta font-semibold text-success">
        <CheckIcon size={14} className="mt-0.5 shrink-0" />
        <span>Added &ldquo;{sum.target.title}&rdquo;. It&apos;s searchable now.</span>
      </p>
    );
  } else if (sum.delta > 0) {
    headline = (
      <>
        <p className="flex items-start gap-1.5 text-meta font-semibold text-success">
          <CheckIcon size={14} className="mt-0.5 shrink-0" />
          <span>
            Added {plural(sum.files, "file", "files")}. {fmt(sum.delta)} more{" "}
            {sum.delta === 1 ? "document is" : "documents are"} searchable.
          </span>
        </p>
        {sum.matched + sum.added > 0 ? (
          <p className="text-caption text-ink-3">
            {fmt(sum.matched)} matched {sum.matched === 1 ? "document" : "documents"} on the public record,{" "}
            {fmt(sum.added)} {sum.added === 1 ? "was" : "were"} new.
          </p>
        ) : null}
        {sum.added > 0 && stillListed ? (
          <p className="mt-1 text-caption text-warning">
            {sum.added === 1 ? "One file didn’t" : `${fmt(sum.added)} files didn’t`} match a missing document, so{" "}
            {sum.added === 1 ? "it was" : "they were"} added on {sum.added === 1 ? "its" : "their"} own. If{" "}
            {sum.added === 1 ? "it is" : "one is"} a missing document, use <strong>Add file</strong> next to that
            document below.
          </p>
        ) : null}
      </>
    );
  } else if (sent && !failed) {
    headline = (
      <p className="text-meta font-semibold text-ink">
        {notAdded.length > 0
          ? "No new documents are searchable."
          : sum.already.length === 1 && sum.files === 0
            ? "This file was already searchable, so nothing changed."
            : "These files were already searchable, so nothing changed."}
      </p>
    );
  }

  let failure: ReactNode = null;
  if (failed) {
    const err = sum.failedError;
    failure = sum.network ? (
      <p>
        Couldn&apos;t reach Copilot. {sent ? "The files before it were added." : "Nothing was added."}
        {sum.notSent > 0 ? ` ${fmt(sum.notSent)} more weren't sent.` : ""}
      </p>
    ) : sent ? (
      <p>
        {sum.failedName} couldn&apos;t be added: {err}. The files before it were added
        {sum.notSent > 0 ? `; ${fmt(sum.notSent)} more weren't sent` : ""}. Try again, or add the files one at a time.
      </p>
    ) : (
      <p>The files couldn&apos;t be added: {err}. Nothing changed. Try again, or add the files one at a time.</p>
    );
  }

  return (
    <>
      {headline}
      {notAdded.length > 0 && !nothingSendable ? (
        <details className="mt-1">
          <summary className="cursor-pointer text-meta text-ink-2">
            {plural(notAdded.length, "file", "files")} not added
          </summary>
          <ul className="mt-1 list-disc pl-4 text-caption text-ink-2">
            {notAdded.map((n, i) => (
              <li key={i}>{n}</li>
            ))}
          </ul>
        </details>
      ) : null}
      {failure ? (
        <Alert tone="danger" compact className="mt-2">
          {failure}
        </Alert>
      ) : null}
    </>
  );
}

/** Intro + Step 1 (open each missing document on the CRTC site) + Step 2 (add the saved files). */
export function GetMissingDocs({
  sync,
  st,
  caseId,
  locked,
}: {
  sync: CaseSync;
  st: CoverageState;
  caseId: string;
  notice: string;
  /** A sync is running, so files cannot be added yet. */
  locked: boolean;
}) {
  const storeKey = `kb-opened:${caseId}`;
  const [opened, setOpened] = useState<string[]>([]);
  const { uploadProgress, uploadSummary: sum, status } = sync;

  // Remember which documents she already opened, across tab switches and reloads of this tab.
  useEffect(() => {
    try {
      const raw = sessionStorage.getItem(storeKey);
      const list: unknown = raw ? JSON.parse(raw) : [];
      setOpened(Array.isArray(list) ? list.filter((u): u is string => typeof u === "string") : []);
    } catch {
      /* storage unavailable: still works for this view */
    }
  }, [storeKey]);
  const save = (next: string[]) => {
    setOpened(next);
    try {
      sessionStorage.setItem(storeKey, JSON.stringify(next));
    } catch {
      /* storage unavailable */
    }
  };

  // The documents still on the CRTC site only, each with a link that is safe to open.
  const blocked = sync.coverage?.blocked ?? [];
  const links = blocked.flatMap((d) => {
    const href = safeHref(d.url);
    return href ? [{ d, href }] : [];
  });
  const openedHere = links.filter((l) => opened.includes(l.href)).length;
  const next = links.find((l) => !opened.includes(l.href));
  const notListed = Math.max(0, st.download - blocked.length);

  function openNext() {
    if (!next) return;
    // Opened straight from her click (one tab per click), so the browser allows it. The CRTC serves
    // the file to her browser; Copilot never fetches it.
    window.open(next.href, "_blank", "noopener,noreferrer");
    save([...opened, next.href]);
  }

  // Keep the steps once the download problem has been fixed, so the section does not reshuffle under her.
  const hadDownload = useRef(false);
  const hadUnreadable = useRef(false);
  if (st.download > 0) hadDownload.current = true;
  if (st.unreadable > 0) hadUnreadable.current = true;
  const showStep1 = hadDownload.current;
  const intro = hadDownload.current
    ? "These are public on the CRTC site, which lets people open them but not tools like Copilot. Optional: open each one, save it, and add them here to make them searchable."
    : hadUnreadable.current
      ? "Copilot couldn't read some files. Syncing again often fixes this. You can also add your own copies here."
      : null;

  const [showAll, setShowAll] = useState(false);
  const shownRows = showAll ? blocked : blocked.slice(0, SHOWN_ROWS);
  const attention = st.download > 0 || st.unreadable > 0;
  const resolved = !attention && (hadDownload.current || hadUnreadable.current);

  const step1Done = !next || !!sum;
  const step2Current = !showStep1 || step1Done || openedHere > 0;
  const disabled = locked || st.adding;
  const processing = st.adding && !!status && ["listing", "ingesting"].includes(status.state);
  const p = status?.progress;

  function pick(list: FileList | null) {
    if (list && list.length) void sync.upload(Array.from(list));
  }

  return (
    <>
      <div className="flex items-center gap-2">
        {attention ? (
          <AlertTriangleIcon className="shrink-0 text-warning" />
        ) : resolved ? (
          <CheckIcon className="shrink-0 text-success" />
        ) : null}
        <h2 id={GET_MISSING_ID} tabIndex={-1} className="text-ui font-semibold text-ink">
          Get the missing documents
        </h2>
      </div>
      {st.download > 0 ? (
        <p role="status" className="mt-2 text-ui text-ink">
          <span className="font-serif text-title font-semibold tabular-nums text-warning">{fmt(st.download)}</span>{" "}
          {st.download === 1 ? "document" : "documents"} left to add
        </p>
      ) : resolved && hadDownload.current ? (
        <p role="status" className="mt-2 text-ui font-medium text-success">
          All missing documents are added.
        </p>
      ) : null}
      {intro ? <p className="mt-2 text-meta text-ink-2">{intro}</p> : null}
      <ol className="mt-5 space-y-6">
        {showStep1 ? (
          <Step marker={{ state: step1Done ? "done" : "current", n: 1 }} title="Open each document and save it.">
            <p className="mt-1 text-meta text-ink-2">
              Each click opens the next one on the CRTC site. Save it (Ctrl+S) into one folder.
            </p>
            <Button
              variant="secondary"
              size={step1Done ? "sm" : "md"}
              className={step1Done ? "mt-3" : "mt-3 w-full"}
              onClick={openNext}
              disabled={!next}
            >
              {next
                ? `${openedHere === 0 ? "Open the first document" : "Open next document"} · ${fmt(openedHere + 1)} of ${fmt(links.length)}`
                : "All documents opened"}
              {next ? <ExternalLinkIcon /> : null}
            </Button>
            <div className="mt-3 h-1 w-full overflow-hidden rounded-full bg-line" aria-hidden="true">
              <div
                className={`h-full rounded-full transition-[width] duration-150 ease-standard ${
                  next ? "bg-accent" : "bg-success"
                }`}
                style={{
                  width: `${links.length ? (openedHere / links.length) * 100 : 0}%`,
                }}
              />
            </div>
            <div className="mt-1 flex min-h-8 items-center justify-between gap-2">
              <p className="text-caption text-ink-2">
                <span className="font-semibold tabular-nums text-ink">{fmt(links.length - openedHere)}</span> left to
                open
                {" · "}
                <span className="tabular-nums">{fmt(openedHere)}</span> opened
              </p>
              {openedHere > 0 ? (
                <Button variant="ghost" size="sm" className="-mr-3 shrink-0" onClick={() => save([])}>
                  <RefreshIcon size={14} />
                  Start over
                </Button>
              ) : null}
            </div>
            {next ? (
              <p className="text-caption text-ink-3">
                Next: <span className="text-ink-2">{next.d.title ?? "Untitled"}</span>
                {next.d.filer ? ` · ${next.d.filer}` : ""}
              </p>
            ) : (
              <p className="text-caption text-ink-3">
                All opened. Add the saved files in step 2; each one you add comes off the count above.
              </p>
            )}
            {notListed > 0 ? (
              <p className="mt-1 text-caption text-ink-3">
                {plural(notListed, "more document appears", "more documents appear")} here once these are added.
              </p>
            ) : null}
          </Step>
        ) : null}

        <Step
          marker={showStep1 ? { state: step2Current ? "current" : "idle", n: 2 } : undefined}
          title="Add the files you saved."
        >
          <label
            className={`${
              step2Current ? buttonClass("secondary", "md", "mt-3 w-full") : buttonClass("secondary", "sm", "mt-3")
            } focus-within:outline focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-ink ${
              disabled ? "cursor-not-allowed !border-line !bg-sunken !text-ink-3" : "cursor-pointer"
            }`}
          >
            <UploadIcon />
            Choose files
            <input
              type="file"
              multiple
              className="sr-only"
              accept={UPLOAD_ACCEPT}
              disabled={disabled}
              onChange={(e) => {
                pick(e.target.files);
                e.target.value = "";
              }}
            />
          </label>
          {st.adding && uploadProgress ? (
            processing ? (
              <div className="mt-2">
                <div className="h-[3px] w-full bg-sunken" aria-hidden="true">
                  <div
                    className="h-full bg-ink transition-[width] duration-150 ease-standard"
                    style={{
                      width: `${p && p.total > 0 ? Math.min(100, (p.done / p.total) * 100) : 0}%`,
                    }}
                  />
                </div>
                <p className="mt-2 text-caption text-ink-2">Syncing the files you added…</p>
              </div>
            ) : (
              <p className="mt-2 flex items-center gap-2 text-caption text-ink-2">
                <Spinner />
                Adding {uploadProgress.name} ({uploadProgress.index} of {uploadProgress.total})…
              </p>
            )
          ) : locked ? (
            <p className="mt-2 text-caption text-ink-3">You can add files when the sync finishes.</p>
          ) : sum ? null : (
            <p className="mt-2 text-caption text-ink-3">
              Or drop the files, or the whole folder, anywhere on this panel. ZIP, PDF, Word, Excel, PowerPoint, HTML,
              text or images (PNG, JPG, TIFF).
            </p>
          )}
          <div aria-live="polite" className="mt-2 empty:hidden">
            {sum && !st.adding ? <AddResult sum={sum} stillListed={st.download > 0} /> : null}
          </div>
          {blocked.length > 0 ? (
            <div className="mt-4">
              <p className="text-caption font-medium text-ink-2">Or add the file for one document</p>
              <ul className="mt-1.5 divide-y divide-line rounded-md border border-line bg-canvas">
                {shownRows.map((d, i) => {
                  const href = safeHref(d.url);
                  const title = d.title ?? "Untitled";
                  return (
                    <li key={d.id ?? `${d.url}-${i}`} className="flex items-center gap-2 py-2 pl-3 pr-2">
                      <div className="min-w-0 flex-1">
                        {/* upstream text: plain text nodes only */}
                        <p className="truncate text-meta text-ink" title={title}>
                          {title}
                        </p>
                        {d.filer ? <p className="truncate text-caption text-ink-3">{d.filer}</p> : null}
                      </div>
                      {href ? (
                        <a
                          href={href}
                          target="_blank"
                          rel="noopener noreferrer"
                          aria-label={`Open ${title} on the CRTC site`}
                          title="Open on the CRTC site"
                          className={buttonClass("ghost", "sm", "shrink-0 px-2")}
                        >
                          <ExternalLinkIcon size={14} />
                        </a>
                      ) : null}
                      <AddFileButton doc={d} sync={sync} disabled={disabled} />
                    </li>
                  );
                })}
              </ul>
              {blocked.length > SHOWN_ROWS ? (
                <Button variant="ghost" size="sm" className="-ml-3 mt-1" onClick={() => setShowAll((v) => !v)}>
                  {showAll ? "Show fewer" : `Show all ${fmt(blocked.length)}`}
                </Button>
              ) : null}
            </div>
          ) : null}
        </Step>
      </ol>
    </>
  );
}
