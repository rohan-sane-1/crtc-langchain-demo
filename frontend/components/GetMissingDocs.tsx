"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { Alert } from "@/components/ui/Alert";
import { Button, buttonClass } from "@/components/ui/Button";
import { CheckIcon, ExternalLinkIcon, UploadIcon } from "@/components/ui/icons";
import { Spinner } from "@/components/ui/Spinner";
import type { CoverageState } from "@/lib/coverage-state";
import { REASONS } from "@/lib/reasons";
import { fmt, UPLOAD_ACCEPT, type CaseSync, type UploadSummary } from "@/lib/use-case-sync";

export const GET_MISSING_ID = "get-missing-docs";
const CRTC_PUBLIC_PROCEEDINGS = "https://applications.crtc.gc.ca/portail-portal/eng/listes-lists/public-proceedings/18";
const plural = (n: number, one: string, many: string) => `${fmt(n)} ${n === 1 ? one : many}`;

type Step1 = { copied: boolean; opened: boolean };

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
        state === "current" ? "bg-ink text-canvas" : "border border-line-strong text-ink-3"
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

function AddResult({ sum }: { sum: UploadSummary }) {
  const notAdded = [
    ...sum.rejected.map((r) => `${r.name}: ${REASONS[r.reason ?? ""] ?? r.reason ?? "Copilot couldn't add this file."}`),
    ...sum.refused.map((n) => `${n}: not a file type Copilot can add.`),
  ];
  const sent = sum.files > 0;
  const failed = sum.failedError !== null;
  const nothingSendable = !sent && !failed && sum.refused.length > 0 && sum.rejected.length === 0;

  let headline: ReactNode = null;
  if (nothingSendable) {
    headline = (
      <p className="text-meta font-semibold text-ink">
        None of these files can be added. Copilot takes ZIP, PDF, Word, Excel, PowerPoint, HTML, text or images.
      </p>
    );
  } else if (sum.delta > 0) {
    headline = (
      <>
        <p className="text-meta font-semibold text-ink">
          Added {plural(sum.files, "file", "files")}. {fmt(sum.delta)} more {sum.delta === 1 ? "document is" : "documents are"}{" "}
          searchable.
        </p>
        {sum.matched + sum.added > 0 ? (
          <p className="text-caption text-ink-3">
            {fmt(sum.matched)} matched {sum.matched === 1 ? "document" : "documents"} on the public record,{" "}
            {fmt(sum.added)} {sum.added === 1 ? "was" : "were"} new.
          </p>
        ) : null}
      </>
    );
  } else if (sent && !failed) {
    headline = (
      <p className="text-meta font-semibold text-ink">
        {notAdded.length > 0
          ? "No new documents are searchable."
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

/** Intro + Step 1 (find the case on the CRTC site) + Step 2 (add the files you downloaded). */
export function GetMissingDocs({
  sync,
  st,
  caseId,
  notice,
  locked,
}: {
  sync: CaseSync;
  st: CoverageState;
  caseId: string;
  notice: string;
  /** A sync is running, so files cannot be added yet. */
  locked: boolean;
}) {
  const storeKey = `kb-step1:${caseId}`;
  const [step1, setStep1] = useState<Step1>({ copied: false, opened: false });
  const [copyLabel, setCopyLabel] = useState(false);
  const [copyFailed, setCopyFailed] = useState(false);
  const { uploadProgress, uploadSummary: sum, status } = sync;

  // Remember what she did in Step 1 across tab switches and reloads of this tab.
  useEffect(() => {
    try {
      const raw = sessionStorage.getItem(storeKey);
      if (raw) setStep1({ copied: false, opened: false, ...(JSON.parse(raw) as Partial<Step1>) });
    } catch {
      /* storage unavailable: still works for this view */
    }
  }, [storeKey]);
  const save = (next: Step1) => {
    setStep1(next);
    try {
      sessionStorage.setItem(storeKey, JSON.stringify(next));
    } catch {
      /* storage unavailable */
    }
  };
  // Starting an add clears Step 1.
  useEffect(() => {
    if (!st.adding) return;
    setStep1({ copied: false, opened: false });
    setCopyFailed(false);
    try {
      sessionStorage.removeItem(storeKey);
    } catch {
      /* storage unavailable */
    }
  }, [st.adding, storeKey]);

  // Keep the steps once the download problem has been fixed, so the section does not reshuffle under her.
  const hadDownload = useRef(false);
  const hadUnreadable = useRef(false);
  if (st.download > 0) hadDownload.current = true;
  if (st.unreadable > 0) hadUnreadable.current = true;
  const showStep1 = hadDownload.current;
  const intro = hadDownload.current
    ? "The CRTC site doesn't let Copilot download these. You can, in your own browser, then add them here."
    : hadUnreadable.current
      ? "Copilot couldn't read some files. Syncing again often fixes this. You can also add your own copies here."
      : null;

  async function copy() {
    try {
      await navigator.clipboard.writeText(notice);
      setCopyFailed(false);
      setCopyLabel(true);
      setTimeout(() => setCopyLabel(false), 2000);
      save({ ...step1, copied: true });
    } catch {
      setCopyFailed(true);
    }
  }

  const confirmation = copyFailed
    ? "Couldn't copy. Select the number and copy it."
    : step1.copied && step1.opened
      ? `Copied ${notice} and opened the list in a new tab. Paste it into the search box, download the files, then come back and add them.`
      : step1.copied
        ? `Copied ${notice}. Open the list and paste it into the search box.`
        : step1.opened
          ? `Opened in a new tab. Search there for ${notice}, download the files, then come back and add them.`
          : "";

  // Once the case has nothing left to download, or an add has produced a result, Step 1 is behind her.
  const step1Done = step1.opened || st.download === 0 || !!sum;
  const step2Current = !showStep1 || step1Done;
  const disabled = locked || st.adding;
  const processing = st.adding && !!status && ["listing", "ingesting"].includes(status.state);
  const p = status?.progress;

  function pick(list: FileList | null) {
    if (list && list.length) void sync.upload(Array.from(list));
  }

  return (
    <>
      <h2 id={GET_MISSING_ID} tabIndex={-1} className="text-ui font-semibold text-ink">
        Get the missing documents
      </h2>
      {intro ? <p className="mt-1 text-meta text-ink-2">{intro}</p> : null}
      <ol className="mt-5 space-y-6">
        {showStep1 ? (
          <Step marker={{ state: step1Done ? "done" : "current", n: 1 }} title="Find this case on the CRTC site.">
            <p className="mt-1 text-meta text-ink-2">
              Open the public proceedings list and search for this case number.
            </p>
            <div className="mt-3 flex h-9 items-center rounded-sm border border-line bg-sunken pl-3 pr-1">
              <span className="flex-1 select-all text-ui font-semibold tabular-nums">{notice}</span>
              <Button variant="ghost" size="sm" onClick={copy}>
                {copyLabel ? "Copied" : "Copy"}
              </Button>
            </div>
            <a
              key="open-list"
              href={CRTC_PUBLIC_PROCEEDINGS}
              target="_blank"
              rel="noopener noreferrer"
              onClick={() => save({ ...step1, opened: true })}
              className={step1Done ? buttonClass("secondary", "sm", "mt-2") : buttonClass("secondary", "md", "mt-2 w-full")}
            >
              {step1Done ? "Open the list again" : "Open CRTC public proceedings"}
              <ExternalLinkIcon />
            </a>
            <p role="status" className="mt-2 text-caption text-ink-2 empty:hidden">
              {confirmation}
            </p>
          </Step>
        ) : null}

        <Step
          marker={showStep1 ? { state: step2Current ? "current" : "idle", n: 2 } : undefined}
          title="Add the files you downloaded."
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
                    style={{ width: `${p && p.total > 0 ? Math.min(100, (p.done / p.total) * 100) : 0}%` }}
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
              Or drop them anywhere on this panel. ZIP, PDF, Word, Excel, PowerPoint, HTML, text or images (PNG, JPG,
              TIFF).
            </p>
          )}
          <div aria-live="polite" className="mt-2 empty:hidden">
            {sum && !st.adding ? <AddResult sum={sum} /> : null}
          </div>
        </Step>
      </ol>
    </>
  );
}
