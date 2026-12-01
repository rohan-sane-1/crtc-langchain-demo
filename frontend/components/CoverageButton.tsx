"use client";

import type { Ref } from "react";
import { Button } from "@/components/ui/Button";
import { Skeleton } from "@/components/ui/Skeleton";
import { Spinner } from "@/components/ui/Spinner";
import { coverageState, type CoverageState } from "@/lib/coverage-state";
import { fmt, type CaseSync } from "@/lib/use-case-sync";

function word(st: CoverageState): { text: string; dot: string | null } {
  switch (st.kind) {
    case "firstListing":
    case "firstIngesting":
      return { text: "Syncing", dot: null };
    case "syncFailed":
    case "listingFailed":
    case "ensureError":
      return st.busy ? { text: "Syncing", dot: null } : { text: "Sync failed", dot: "bg-danger" };
    case "download":
      // Not a fault: the rest is public on the CRTC site, which only lets people (not tools) open it.
      return st.busy ? { text: "Syncing", dot: null } : { text: `${fmt(st.download)} missing`, dot: "bg-warning" };
    case "unreadable":
      return st.busy ? { text: "Syncing", dot: null } : { text: "Incomplete", dot: "bg-danger" };
    case "waiting":
    case "unsupported":
    case "scannedPages":
    case "partial":
      return st.busy ? { text: "Syncing", dot: null } : { text: "Incomplete", dot: "bg-ink-3" };
    case "complete":
      return st.busy ? { text: "Syncing", dot: null } : { text: "Complete", dot: "bg-success" };
    case "never":
      return { text: "Not synced", dot: "bg-ink-3" };
    case "empty":
      return st.busy ? { text: "Syncing", dot: null } : { text: "No documents", dot: "bg-ink-3" };
    default:
      return { text: "", dot: null };
  }
}

/** Header state button: a word, never a number. Opens the documents panel. */
export function CoverageButton({
  sync,
  controls,
  expanded,
  onShow,
  buttonRef,
}: {
  sync: CaseSync;
  controls: string;
  /** Set only below xl, where the panel is a drawer. */
  expanded?: boolean;
  onShow: (el: HTMLElement | null) => void;
  buttonRef?: Ref<HTMLButtonElement>;
}) {
  const st = coverageState(sync);
  if (st.kind === "loading") return <Skeleton className="h-8 w-28" />;
  const w = word(st);
  return (
    <Button
      ref={buttonRef}
      variant="secondary"
      size="sm"
      aria-label={`Document coverage: ${w.text.toLowerCase()}. Show documents`}
      aria-controls={controls}
      aria-expanded={expanded}
      onClick={(e) => onShow(e.currentTarget)}
    >
      {w.dot ? <span aria-hidden="true" className={`size-2 rounded-full ${w.dot}`} /> : <Spinner />}
      {w.text}
    </Button>
  );
}
