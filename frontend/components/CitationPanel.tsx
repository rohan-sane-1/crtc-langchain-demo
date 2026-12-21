"use client";

import { useEffect, useRef } from "react";
import { buttonClass, Button } from "@/components/ui/Button";
import { DownloadIcon, ExternalLinkIcon, XIcon } from "@/components/ui/icons";
import { API_URL, type Citation } from "@/lib/api";
import { safeHref } from "@/lib/safe-url";

const FOCUSABLE = 'a[href], button:not([disabled]), [tabindex]:not([tabindex="-1"])';

export function CitationPanel({ citation, onClose }: { citation: Citation; onClose: () => void }) {
  const href = safeHref(citation.url);
  const downloadHref = citation.document_id
    ? `${API_URL}/documents/${encodeURIComponent(citation.document_id)}/download`
    : null;
  const panel = useRef<HTMLElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const opener = useRef<Element | null>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  // Remember where focus was; restore it when the panel goes away.
  useEffect(() => {
    opener.current = document.activeElement;
    return () => {
      if (opener.current instanceof HTMLElement && document.contains(opener.current)) opener.current.focus();
    };
  }, []);

  // Move focus to the heading on open and whenever another source is chosen.
  useEffect(() => {
    heading.current?.focus();
  }, [citation]);

  // Escape closes; below xl, Tab cycles within the panel.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        onCloseRef.current();
        return;
      }
      if (e.key !== "Tab" || !panel.current || !window.matchMedia("(max-width: 1279px)").matches) return;
      const items = Array.from(panel.current.querySelectorAll<HTMLElement>(FOCUSABLE));
      const first = items[0];
      const last = items[items.length - 1];
      const active = document.activeElement;
      if (!panel.current.contains(active)) {
        e.preventDefault();
        first?.focus();
      } else if (e.shiftKey && (active === first || active === heading.current)) {
        e.preventDefault();
        last?.focus();
      } else if (!e.shiftKey && active === last) {
        e.preventDefault();
        first?.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  const paras =
    citation.para_start === citation.para_end
      ? `¶ ${citation.para_start}`
      : `¶ ${citation.para_start}–${citation.para_end}`;
  return (
    <>
      <div aria-hidden="true" className="fixed inset-0 z-[55] bg-scrim xl:hidden" onClick={onClose} />
      <aside
        ref={panel}
        role="complementary"
        aria-label="Source"
        className="fixed inset-y-0 right-0 z-[60] w-full animate-slide-in overflow-y-auto border-l border-line bg-canvas shadow-overlay sm:w-[400px] xl:w-[360px] xl:shadow-none"
      >
        <div className="flex h-14 items-center justify-between border-b border-line px-5">
          <h2 ref={heading} tabIndex={-1} className="text-ui font-semibold outline-none">
            Source {citation.id.replace("c", "")}
          </h2>
          <Button variant="ghost" size="sm" onClick={onClose} aria-label="Close source panel">
            <XIcon />
            Close
          </Button>
        </div>
        {/* All fields below are upstream filing text: plain text nodes only. */}
        <div className="space-y-5 px-5 py-5">
          <p className="font-serif text-title font-semibold text-ink">{citation.doc_title ?? "Untitled document"}</p>
          <dl className="grid grid-cols-[72px_1fr] gap-x-3 gap-y-1.5 text-meta">
            <dt className="text-ink-3">Filer</dt>
            <dd className="text-ink">{citation.filer ?? "not recorded"}</dd>
            <dt className="text-ink-3">Filed</dt>
            <dd className="text-ink">{citation.filed_date ?? "not recorded"}</dd>
            <dt className="text-ink-3">Location</dt>
            <dd className="text-ink">
              {citation.cite ? (
                citation.cite
              ) : (
                <>
                  {paras}
                  {citation.page ? ` · page ${citation.page}` : ""}
                </>
              )}
            </dd>
          </dl>
          <div>
            <p className="mb-1.5 text-caption font-medium text-ink-3">Passage</p>
            <blockquote className="whitespace-pre-wrap rounded-md border-l-2 border-ink bg-sunken p-4 font-serif text-read text-ink">
              {citation.snippet}
            </blockquote>
          </div>
          <div className="flex flex-wrap gap-2">
            {downloadHref ? (
              // Same-site GET: the HttpOnly session cookie authenticates it; the server sends
              // Content-Disposition: attachment, so the browser saves this exact file.
              <a href={downloadHref} download className={buttonClass("secondary")}>
                Download document
                <DownloadIcon />
              </a>
            ) : null}
            {href ? (
              <a href={href} target="_blank" rel="noopener noreferrer" className={buttonClass("ghost")}>
                View on CRTC
                <ExternalLinkIcon />
              </a>
            ) : null}
            {!downloadHref && !href ? (
              <p className="text-meta text-ink-3">No public link available for this document.</p>
            ) : null}
          </div>
        </div>
      </aside>
    </>
  );
}
