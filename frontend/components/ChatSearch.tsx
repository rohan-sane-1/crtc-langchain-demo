"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { fmtDateTime, fullDateTime } from "@/components/ui/format";
import { SearchIcon, XIcon } from "@/components/ui/icons";
import { Spinner } from "@/components/ui/Spinner";
import { api, ApiError, type ChatSearchHit } from "@/lib/api";

const MIN_CHARS = 2;
const DEBOUNCE_MS = 250;

/** `text` with each case-insensitive occurrence of `q` wrapped in <mark>, built from text nodes. */
function Highlight({ text, q }: { text: string; q: string }) {
  const parts: ReactNode[] = [];
  const lower = text.toLowerCase();
  const needle = q.toLowerCase();
  let at = 0;
  for (let i = lower.indexOf(needle); needle && i >= 0; i = lower.indexOf(needle, at)) {
    if (i > at) parts.push(text.slice(at, i));
    parts.push(
      <mark key={i} className="rounded-sm bg-warning-bg px-0.5 text-ink">
        {text.slice(i, i + needle.length)}
      </mark>,
    );
    at = i + needle.length;
  }
  parts.push(text.slice(at));
  return <>{parts}</>;
}

/** Search state shared by the field and the results, so a page can place them apart. */
export function useChatSearch() {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<ChatSearchHit[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const term = q.trim().replace(/\s+/g, " ");
  const active = term.length >= MIN_CHARS;

  useEffect(() => {
    if (!active) {
      setHits(null);
      setLoading(false);
      setError(null);
      return;
    }
    const ctrl = new AbortController();
    setLoading(true);
    const t = setTimeout(() => {
      api<ChatSearchHit[]>(`/chats/search?q=${encodeURIComponent(term)}`, {
        signal: ctrl.signal,
      })
        .then((h) => {
          setHits(h);
          setError(null);
        })
        .catch((e) => {
          if (ctrl.signal.aborted) return;
          setError(e instanceof ApiError ? e.message : "Couldn't search your chats.");
        })
        .finally(() => !ctrl.signal.aborted && setLoading(false));
    }, DEBOUNCE_MS);
    return () => {
      clearTimeout(t);
      ctrl.abort();
    };
  }, [term, active]);

  return { q, setQ, term, active, hits, loading, error };
}

export type ChatSearchState = ReturnType<typeof useChatSearch>;

/** The search field. ↓ moves into the results; Esc clears; "/" or Ctrl+K focuses it from anywhere. */
export function ChatSearchField({
  search,
  resultsId,
  className = "",
  shortcut = false,
}: {
  search: ChatSearchState;
  resultsId: string;
  className?: string;
  /** Listen for "/" and Ctrl+K. Only one field on the page should. */
  shortcut?: boolean;
}) {
  const input = useRef<HTMLInputElement>(null);
  const router = useRouter();

  useEffect(() => {
    if (!shortcut) return;
    const onKey = (e: globalThis.KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      const typing = !!el && (el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName));
      if ((e.key === "k" && (e.ctrlKey || e.metaKey)) || (e.key === "/" && !typing)) {
        e.preventDefault();
        input.current?.focus();
        input.current?.select();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [shortcut]);

  return (
    <div className={`relative ${className}`}>
      <SearchIcon className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-3" />
      <input
        ref={input}
        type="search"
        value={search.q}
        onChange={(e) => search.setQ(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape" && search.q) {
            e.preventDefault();
            search.setQ("");
          } else if (e.key === "ArrowDown") {
            const first = document.getElementById(resultsId)?.querySelector<HTMLElement>("a");
            if (first) {
              e.preventDefault();
              first.focus();
            }
          } else if (e.key === "Enter" && search.hits?.length) {
            e.preventDefault();
            router.push(`/chat/${search.hits[0].id}`);
          }
        }}
        placeholder="Search chats"
        aria-label="Search chats"
        aria-controls={resultsId}
        autoComplete="off"
        spellCheck={false}
        className="h-8 w-full rounded-sm border border-line bg-canvas pl-8 pr-8 text-ui text-ink placeholder:text-ink-3 focus:border-line-strong focus:outline-none focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-ink [&::-webkit-search-cancel-button]:hidden"
      />
      {search.loading ? (
        <Spinner className="absolute right-2.5 top-1/2 -translate-y-1/2" />
      ) : search.q ? (
        <button
          type="button"
          aria-label="Clear search"
          onClick={() => {
            search.setQ("");
            input.current?.focus();
          }}
          className="absolute right-1.5 top-1/2 flex size-6 -translate-y-1/2 items-center justify-center rounded-sm text-ink-3 hover:bg-hover hover:text-ink"
        >
          <XIcon size={14} />
        </button>
      ) : null}
    </div>
  );
}

/** Results list. `dense` is the sidebar version; otherwise a bordered list with dates. */
export function ChatSearchResults({
  search,
  id,
  dense = false,
  activeId,
}: {
  search: ChatSearchState;
  id: string;
  dense?: boolean;
  activeId?: string;
}) {
  const { hits, term, error, loading } = search;

  function onKey(e: KeyboardEvent<HTMLUListElement>) {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    const links = Array.from(e.currentTarget.querySelectorAll<HTMLElement>("a"));
    const i = links.indexOf(document.activeElement as HTMLElement);
    if (i < 0) return;
    e.preventDefault();
    const next = e.key === "ArrowDown" ? links[i + 1] : links[i - 1];
    if (next) next.focus();
    else if (e.key === "ArrowUp") document.querySelector<HTMLInputElement>('input[aria-label="Search chats"]')?.focus();
  }

  const status = error
    ? error
    : hits === null
      ? loading
        ? "Searching…"
        : ""
      : hits.length === 0
        ? `No chats match “${term}”.`
        : `${hits.length} ${hits.length === 1 ? "chat" : "chats"} found.`;

  return (
    <div id={id}>
      <p
        role="status"
        className={
          hits && hits.length > 0
            ? "sr-only"
            : `${dense ? "px-3 pt-2" : "py-6 text-center"} text-meta ${error ? "text-danger" : "text-ink-3"}`
        }
      >
        {status}
      </p>
      {hits && hits.length > 0 ? (
        <ul onKeyDown={onKey} className={dense ? "space-y-0.5 pt-1" : "rounded-md border border-line bg-canvas"}>
          {hits.map((h) => {
            const active = activeId === h.id;
            return (
              <li key={h.id} className={dense ? "" : "border-b border-line last:border-0"}>
                <Link
                  href={`/chat/${h.id}`}
                  aria-current={active ? "page" : undefined}
                  className={
                    dense
                      ? `block rounded-sm px-3 py-1.5 transition-colors duration-120 ease-standard focus-visible:outline focus-visible:outline-2 focus-visible:outline-ink ${
                          active ? "bg-canvas" : "hover:bg-hover"
                        }`
                      : "flex items-start justify-between gap-4 px-4 py-3 transition-colors duration-120 ease-standard hover:bg-hover focus-visible:outline focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ink"
                  }
                >
                  <span className="min-w-0 flex-1">
                    <span className={`block truncate text-ui ${dense ? "text-ink-2" : "font-medium text-ink"}`}>
                      {h.match === "title" ? <Highlight text={h.title} q={term} /> : h.title}
                    </span>
                    {h.snippet ? (
                      <span className="mt-0.5 line-clamp-2 block text-caption text-ink-3">
                        <Highlight text={h.snippet} q={term} />
                      </span>
                    ) : null}
                  </span>
                  {dense ? null : (
                    <span className="shrink-0 text-meta tabular-nums text-ink-3" title={fullDateTime(h.updated_at)}>
                      {fmtDateTime(h.updated_at)}
                    </span>
                  )}
                </Link>
              </li>
            );
          })}
        </ul>
      ) : null}
    </div>
  );
}

/** Convenience: an id pair for a field and its results. */
export function useSearchIds() {
  const base = useId();
  return `${base}-results`;
}
