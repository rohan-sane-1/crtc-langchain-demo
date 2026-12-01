"use client";

import { useEffect, useRef, useState, type DragEvent, type Ref } from "react";
import { Coverage, COVERAGE_HEADING_ID } from "@/components/Coverage";
import { DropOverlay } from "@/components/DropOverlay";
import { GET_MISSING_ID, GetMissingDocs } from "@/components/GetMissingDocs";
import { Button, buttonClass } from "@/components/ui/Button";
import { ExternalLinkIcon, XIcon } from "@/components/ui/icons";
import { Skeleton } from "@/components/ui/Skeleton";
import type { CaseSummary } from "@/lib/api";
import { coverageState } from "@/lib/coverage-state";
import { droppedFiles } from "@/lib/dropped-files";
import { safeHref } from "@/lib/safe-url";
import type { CaseSync } from "@/lib/use-case-sync";

export const ASIDE_ID = "context-panel";

/** The first section heading: where focus lands when someone asks to see the documents. */
export const panelHeading = () =>
  document.getElementById(GET_MISSING_ID) ?? document.getElementById(COVERAGE_HEADING_ID);

const hasFiles = (e: { dataTransfer: DataTransfer | null }) =>
  !!e.dataTransfer && Array.from(e.dataTransfer.types).includes("Files");

const SECTION = "px-5 py-6";
const DIVIDED = `${SECTION} border-t border-line`;

/** The right-hand aside (a drawer below xl): get the missing documents, coverage, about this case. */
export function DocumentsPanel({
  chatId,
  sync,
  theCase,
  open,
  onClose,
  asideRef,
  closeRef,
}: {
  chatId: string;
  sync: CaseSync;
  theCase: CaseSummary | null;
  open: boolean;
  onClose: () => void;
  asideRef: Ref<HTMLElement>;
  closeRef: Ref<HTMLButtonElement>;
}) {
  const st = coverageState(sync);
  const [dragging, setDragging] = useState(false);
  const depth = useRef(0);
  const locked = st.running || st.adding;
  const caseHref = safeHref(theCase?.source_url ?? null);
  const showGet = !!theCase && !st.firstSync && (st.fixable || st.adding || !!sync.uploadSummary);

  // A file dropped outside the panel must not navigate the page away.
  useEffect(() => {
    const stop = (e: globalThis.DragEvent) => {
      if (e.dataTransfer && Array.from(e.dataTransfer.types).includes("Files")) e.preventDefault();
    };
    const reset = () => {
      depth.current = 0;
      setDragging(false);
    };
    document.addEventListener("dragover", stop);
    document.addEventListener("drop", stop);
    document.addEventListener("drop", reset);
    document.addEventListener("dragend", reset);
    return () => {
      document.removeEventListener("dragover", stop);
      document.removeEventListener("drop", stop);
      document.removeEventListener("drop", reset);
      document.removeEventListener("dragend", reset);
    };
  }, []);

  function onDragEnter(e: DragEvent<HTMLElement>) {
    if (!hasFiles(e)) return;
    depth.current += 1;
    setDragging(true);
  }
  function onDragLeave(e: DragEvent<HTMLElement>) {
    if (!hasFiles(e)) return;
    depth.current = Math.max(0, depth.current - 1);
    if (depth.current === 0) setDragging(false);
  }
  function onDragOver(e: DragEvent<HTMLElement>) {
    if (hasFiles(e)) e.preventDefault();
  }
  function onDrop(e: DragEvent<HTMLElement>) {
    if (!hasFiles(e)) return;
    e.preventDefault();
    depth.current = 0;
    setDragging(false);
    if (locked) return;
    const files = droppedFiles(e.dataTransfer); // read now: the drop data is gone after this handler
    void files.then((list) => (list.length ? sync.upload(list) : undefined));
  }

  return (
    <aside
      ref={asideRef}
      id={ASIDE_ID}
      aria-label="Documents"
      onDragEnter={onDragEnter}
      onDragLeave={onDragLeave}
      onDragOver={onDragOver}
      onDrop={onDrop}
      className={`relative min-h-0 bg-canvas max-xl:fixed max-xl:inset-y-0 max-xl:right-0 max-xl:z-50 max-xl:w-full max-xl:overflow-y-auto max-xl:shadow-overlay sm:max-xl:w-[400px] xl:static xl:block xl:overflow-y-auto xl:border-l xl:border-line ${
        open ? "" : "max-xl:hidden"
      }`}
    >
      <div className="flex h-14 items-center justify-between border-b border-line px-5">
        <p className="text-meta font-semibold text-ink-2">Documents</p>
        <Button
          ref={closeRef}
          variant="ghost"
          size="sm"
          aria-label="Close documents"
          className="xl:hidden"
          onClick={onClose}
        >
          <XIcon />
          Close
        </Button>
      </div>

      {showGet && theCase ? (
        <section
          className={`${SECTION} border-l-4 ${
            st.download + st.unreadable > 0
              ? "border-warning bg-warning-bg"
              : !st.adding && sync.uploadSummary
                ? "border-success bg-success-bg"
                : "border-transparent"
          }`}
        >
          <GetMissingDocs sync={sync} st={st} caseId={theCase.id} notice={theCase.notice_number} locked={locked} />
        </section>
      ) : null}

      <section className={showGet ? DIVIDED : SECTION}>
        <Coverage sync={sync} st={st} first={!showGet} />
      </section>

      <section className={DIVIDED}>
        <h2 className="text-ui font-semibold text-ink">About this case</h2>
        {theCase ? (
          <>
            <p className="mt-2 text-meta font-medium tabular-nums text-ink-2">{theCase.notice_number}</p>
            {/* upstream text: plain text node only */}
            <p className="mt-1 font-serif text-ui text-ink">{theCase.title}</p>
            {caseHref ? (
              <a
                href={caseHref}
                target="_blank"
                rel="noopener noreferrer"
                className={buttonClass("ghost", "sm", "-ml-3 mt-2")}
              >
                Notice on the CRTC site
                <ExternalLinkIcon />
              </a>
            ) : null}
          </>
        ) : (
          <div className="mt-2 space-y-2">
            <Skeleton className="h-4 w-24" />
            <Skeleton className="h-4 w-full" />
          </div>
        )}
      </section>

      <p className="px-5 py-4 text-caption text-ink-3">
        Thread id: <span className="select-all tabular-nums">{chatId}</span>
      </p>

      <DropOverlay
        visible={dragging}
        locked={locked}
        adding={st.adding}
        notice={theCase?.notice_number ?? "this case"}
      />
    </aside>
  );
}
