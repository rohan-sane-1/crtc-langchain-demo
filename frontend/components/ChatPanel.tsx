"use client";

import { Fragment, useEffect, useRef, useState, type ReactNode } from "react";
import { CitationPanel } from "@/components/CitationPanel";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { ArrowUpIcon, ThumbDownIcon, ThumbUpIcon } from "@/components/ui/icons";
import { Skeleton } from "@/components/ui/Skeleton";
import {
  api,
  ApiError,
  type AnswerParagraph,
  type ChatEvent,
  type ChatMessage,
  type Citation,
  type StructuredAnswer,
} from "@/lib/api";
import { postSSE } from "@/lib/sse";

type Queued = { text: string; failed: boolean };

const PRESETS = [
  "Main themes in this case",
  "Industry positions (who argues what)",
  "Anything that relates to Rogers?",
  "What did the CRTC decide?",
];

// Sync progress lives only in the scope row, so the answer area never shows counts or a bar.
function toolLabel(name: string, label: string): string {
  if (name === "check_kb_status") return "Looking at what's searchable…";
  if (name === "refresh_knowledge_base") return "Syncing new documents…";
  return label;
}

const pillBase =
  "mx-0.5 inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-full border px-1 align-[1px] font-sans text-caption font-semibold tabular-nums transition-colors duration-120 ease-standard";

// The backend builds a fresh object per paragraph, so the same source can appear several times.
const sameCite = (a: Citation | null, b: Citation) =>
  !!a && a.id === b.id && a.snippet === b.snippet && a.para_start === b.para_start && a.doc_title === b.doc_title;

const citeLabel = (c: Citation) => `Source ${c.id.replace("c", "")}: ${c.doc_title ?? "Untitled document"}`;

function Paragraph({
  p,
  onCite,
  open,
}: {
  p: AnswerParagraph;
  onCite: (c: Citation) => void;
  open: Citation | null;
}) {
  const byId = new Map(p.citations.map((c) => [c.id, c]));
  const parts = p.text.split(/(\[c\d+\])/g);
  const content = parts.map((part, i) => {
    const m = /^\[(c\d+)\]$/.exec(part);
    const cite = m ? byId.get(m[1]) : undefined;
    if (!cite) return <Fragment key={i}>{part}</Fragment>;
    const selected = sameCite(open, cite);
    return (
      <button
        key={i}
        type="button"
        onClick={() => onCite(cite)}
        title={cite.doc_title ?? undefined}
        aria-label={citeLabel(cite)}
        aria-pressed={selected}
        className={`${pillBase} ${
          selected
            ? "border-accent bg-accent text-white"
            : "border-line bg-sunken text-ink-2 hover:bg-hover hover:text-ink"
        }`}
      >
        {cite.id.replace("c", "")}
      </button>
    );
  });
  if (p.kind === "heading")
    return <h2 className="mt-6 font-serif text-title font-semibold text-ink first:mt-0">{content}</h2>;
  if (p.kind === "note")
    return <p className="mt-3 border-l-2 border-line pl-3 font-sans text-meta text-ink-3 first:mt-0">{content}</p>;
  return <p className="mt-3 font-serif text-read text-ink first:mt-0">{content}</p>;
}

function Answer({
  m,
  onCite,
  onFeedback,
  rated,
  open,
}: {
  m: ChatMessage;
  onCite: (c: Citation) => void;
  onFeedback: (score: 0 | 1) => void;
  rated: 0 | 1 | undefined;
  open: Citation | null;
}) {
  const s: StructuredAnswer | null = m.structured;
  // Sources: distinct citation objects from the paragraphs, in first-appearance order.
  const sources: Citation[] = [];
  if (s) {
    for (const p of s.paragraphs) for (const c of p.citations) if (!sources.some((x) => sameCite(x, c))) sources.push(c);
  }
  return (
    <div>
      <p className="mb-2 text-meta font-semibold text-ink-2">Answer</p>
      {s && !s.citation_valid ? (
        <Alert tone="warning" role="alert" className="mb-3">
          <p>Some statements below could not be tied to a source passage. Verify before relying on them.</p>
        </Alert>
      ) : null}
      {s ? (
        s.paragraphs.map((p, i) => <Paragraph key={i} p={p} onCite={onCite} open={open} />)
      ) : m.content === "Stopped." ? (
        <p className="text-meta text-ink-3">{m.content}</p>
      ) : (
        <p className="font-serif text-read text-ink">{m.content}</p>
      )}
      {sources.length > 0 ? (
        <div className="mt-4 flex flex-wrap items-center gap-2">
          <span className="text-meta font-medium text-ink-2">Sources</span>
          {sources.slice(0, 6).map((c, i) => (
            <button
              key={`${c.id}-${i}`}
              type="button"
              onClick={() => onCite(c)}
              className="inline-flex h-10 items-center gap-1.5 rounded-sm border border-line bg-canvas px-2 text-meta text-ink-2 transition-colors duration-120 ease-standard hover:bg-hover hover:text-ink md:h-7"
            >
              <span
                className="inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-full border border-line bg-sunken px-1 text-caption font-semibold tabular-nums"
              >
                {c.id.replace("c", "")}
              </span>
              <span className="max-w-[160px] truncate">{c.doc_title ?? "Untitled document"}</span>
            </button>
          ))}
          {sources.length > 6 ? <span className="text-meta text-ink-3">+{sources.length - 6} more</span> : null}
        </div>
      ) : null}
      {m.run_id ? (
        <div className="mt-3 flex items-center gap-1 text-meta text-ink-3">
          <span className="mr-1">Was this helpful?</span>
          {([1, 0] as const).map((score) => {
            const selected = rated === score;
            return (
              <button
                key={score}
                type="button"
                onClick={() => onFeedback(score)}
                disabled={rated !== undefined}
                aria-label={score ? "Helpful" : "Not helpful"}
                aria-pressed={selected}
                className={`inline-flex size-10 items-center justify-center rounded-sm transition-colors duration-120 ease-standard md:size-8 ${
                  selected
                    ? "bg-sunken text-ink"
                    : rated !== undefined
                      ? "text-ink-4"
                      : "text-ink-2 hover:bg-hover hover:text-ink"
                }`}
              >
                {score ? <ThumbUpIcon /> : <ThumbDownIcon />}
              </button>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}

function QueueAction({ onClick, children }: { onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="inline-flex h-10 items-center px-1 text-ink-2 underline underline-offset-2 transition-colors duration-120 ease-standard hover:text-ink md:h-6"
    >
      {children}
    </button>
  );
}

export function ChatPanel({
  chatId,
  onTurnDone,
  scope,
}: {
  chatId: string;
  onTurnDone?: () => void;
  /** First row of the composer block: what answers can see. */
  scope?: ReactNode;
}) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [streaming, setStreaming] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [status, setStatus] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [input, setInput] = useState("");
  const [queued, setQueuedState] = useState<Queued | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const [citation, setCitation] = useState<Citation | null>(null);
  const [rated, setRated] = useState<Record<string, 0 | 1>>({});
  const bottom = useRef<HTMLDivElement>(null);
  const inputEl = useRef<HTMLInputElement>(null);
  // Refs mirror state the async turn code reads after awaits.
  const queuedRef = useRef<Queued | null>(null);
  const streamingRef = useRef(false);
  const stoppingRef = useRef(false);
  // Bumped when the chat changes or the panel unmounts, so late callbacks do nothing.
  const genRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);
  const timersRef = useRef(new Set<number>());
  const retryTimerRef = useRef<number | null>(null);
  const announceTimerRef = useRef<number | null>(null);
  const [narrow, setNarrow] = useState(false);

  const later = (fn: () => void, ms: number) => {
    const id = window.setTimeout(() => {
      timersRef.current.delete(id);
      fn();
    }, ms);
    timersRef.current.add(id);
    return id;
  };

  const setQueued = (q: Queued | null) => {
    queuedRef.current = q;
    setQueuedState(q);
  };
  const announce = (text: string) => {
    if (announceTimerRef.current !== null) window.clearTimeout(announceTimerRef.current);
    setAnnouncement("");
    announceTimerRef.current = window.setTimeout(() => {
      announceTimerRef.current = null;
      setAnnouncement(text);
    }, 50);
  };
  const focusInput = (end = false) =>
    requestAnimationFrame(() => {
      const el = inputEl.current;
      if (!el) return;
      el.focus();
      if (end) el.setSelectionRange(el.value.length, el.value.length);
    });

  const runTurn = async (content: string, opts: { fromQueue?: boolean; retried?: boolean } = {}): Promise<void> => {
    const localId = `local-${Date.now()}`;
    const gen = genRef.current;
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    stoppingRef.current = false;
    setStopping(false);
    streamingRef.current = true;
    setStreaming(true);
    setError(null);
    setDraft("");
    setStatus("Thinking…");
    setMessages((ms) => [
      ...ms,
      { id: localId, role: "user", content, structured: null, run_id: null, created_at: "" },
    ]);
    let outcome: "final" | "stopped" | "error" = "error";
    let retryAfterBusy = false;
    const onEvent = (e: ChatEvent) => {
      switch (e.event) {
        case "token":
          setDraft((d) => d + e.data.text);
          break;
        case "tool_start":
          setDraft("");
          setStatus(toolLabel(e.data.name, e.data.label));
          break;
        case "tool_end":
          break;
        case "status":
          setStatus(e.data.label);
          break;
        case "progress":
          break; // shown in the scope row, not in the conversation
        case "final":
          outcome = "final";
          setMessages((ms) => [
            ...ms,
            {
              id: e.data.message_id,
              role: "assistant",
              content: "",
              structured: e.data.answer,
              run_id: e.data.run_id,
              created_at: "",
            },
          ]);
          setDraft("");
          break;
        case "stopped":
          outcome = "stopped";
          setMessages((ms) => [
            ...ms,
            {
              id: e.data.message_id ?? `local-stopped-${Date.now()}`,
              role: "assistant",
              content: "Stopped.",
              structured: e.data.answer,
              run_id: null,
              created_at: "",
            },
          ]);
          setDraft("");
          break;
        case "error":
          setError(e.data.message);
          break;
      }
    };
    let ended = false; // a terminal event arrived
    const track = (e: ChatEvent) => {
      if (e.event === "final" || e.event === "error" || e.event === "skip" || e.event === "stopped") ended = true;
      onEvent(e);
    };
    try {
      await postSSE(`/chats/${chatId}/messages`, { content }, track, ctrl.signal);
      if (gen !== genRef.current) return;
      if (!ended && stoppingRef.current) {
        outcome = "stopped";
        setMessages((ms) => [
          ...ms,
          { id: `local-stopped-${Date.now()}`, role: "assistant", content: "Stopped.", structured: null, run_id: null, created_at: "" },
        ]);
      } else if (!ended) {
        setError("The answer did not arrive. Reload to see it, if it finished.");
      }
    } catch (e) {
      if (gen !== genRef.current) return; // chat changed or panel unmounted
      const busy = e instanceof ApiError && (e.status === 409 || e.status === 429);
      if (busy && opts.fromQueue && !opts.retried) {
        // The previous turn had not fully cleared yet: undo and try once more shortly.
        retryAfterBusy = true;
        setMessages((ms) => ms.filter((m) => m.id !== localId));
        setQueued({ text: content, failed: false });
      } else {
        if (opts.fromQueue) {
          setMessages((ms) => ms.filter((m) => m.id !== localId));
          setInput((cur) => (cur ? `${cur} ${content}` : content).slice(0, 2000));
        }
        setError(e instanceof ApiError ? e.message : "Connection lost. Reload to see the answer, if it finished.");
      }
    }
    setDraft("");
    setStatus(null);
    stoppingRef.current = false;
    setStopping(false);

    if (retryAfterBusy) {
      retryTimerRef.current = later(() => {
        retryTimerRef.current = null;
        const q = queuedRef.current;
        if (!q || q.failed) {
          streamingRef.current = false;
          setStreaming(false);
          return;
        }
        setQueued(null);
        void runTurn(q.text, { fromQueue: true, retried: true });
      }, 1000);
      return;
    }
    const next = queuedRef.current;
    // A failed queued item is never sent automatically.
    if (next && !next.failed && outcome !== "error") {
      // Hand straight over to the queued question; the input never sees an idle gap.
      setQueued(null);
      announce(outcome === "stopped" ? "Answer stopped. Sending your queued question." : "Sending your queued question.");
      onTurnDone?.();
      later(() => void runTurn(next.text, { fromQueue: true }), 0);
      return;
    }
    if (outcome === "stopped") announce("Answer stopped.");
    if (next && !next.failed && outcome === "error") {
      setQueued({ text: next.text, failed: true });
      announce("Your queued question was not sent because the previous answer failed.");
    }
    streamingRef.current = false;
    setStreaming(false);
    onTurnDone?.();
  };

  const stop = async () => {
    if (!streamingRef.current || stoppingRef.current) return;
    focusInput();
    if (retryTimerRef.current !== null) {
      // Nothing is running in the retry window: drop the pending retry and give the text back.
      window.clearTimeout(retryTimerRef.current);
      timersRef.current.delete(retryTimerRef.current);
      retryTimerRef.current = null;
      const q = queuedRef.current;
      setQueued(null);
      if (q) setInput((cur) => (cur.trim() ? `${cur.trimEnd()} ${q.text}` : q.text).slice(0, 2000));
      streamingRef.current = false;
      setStreaming(false);
      announce("Answer stopped.");
      onTurnDone?.();
      return;
    }
    stoppingRef.current = true;
    setStopping(true);
    try {
      await api(`/chats/${chatId}/turn/cancel`, { method: "POST" });
    } catch (e) {
      stoppingRef.current = false;
      setStopping(false);
      setError(e instanceof ApiError ? e.message : "Could not stop the answer.");
    }
  };

  useEffect(() => {
    let current = true;
    api<ChatMessage[]>(`/chats/${chatId}/messages`)
      .then((ms) => {
        if (!current) return;
        setMessages(ms);
        setLoaded(true);
        if (ms.length === 0 && window.matchMedia("(min-width: 768px)").matches) focusInput();
      })
      .catch((e) => {
        if (!current) return;
        setLoaded(true);
        setError(e instanceof ApiError ? `Could not load earlier messages: ${e.message}` : "Could not load earlier messages.");
      });
    const timers = timersRef.current;
    return () => {
      // Leaving this chat: abort the stream and drop timers and the queue so nothing sends to it later.
      current = false;
      genRef.current += 1;
      abortRef.current?.abort();
      abortRef.current = null;
      timers.forEach((id) => window.clearTimeout(id));
      timers.clear();
      retryTimerRef.current = null;
      streamingRef.current = false;
      stoppingRef.current = false;
      queuedRef.current = null;
      setMessages([]);
      setLoaded(false);
      setStreaming(false);
      setStopping(false);
      setStatus(null);
      setDraft("");
      setError(null);
      setQueuedState(null);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [chatId]);

  useEffect(() => {
    const mq = window.matchMedia("(max-width: 639px)");
    const upd = () => setNarrow(mq.matches);
    upd();
    mq.addEventListener("change", upd);
    return () => mq.removeEventListener("change", upd);
  }, []);

  // Asking to see the documents closes any open source, so the panel is not hidden behind it.
  useEffect(() => {
    const close = () => setCitation(null);
    window.addEventListener("kb:show-documents", close);
    return () => window.removeEventListener("kb:show-documents", close);
  }, []);

  useEffect(() => {
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    bottom.current?.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "end" });
  }, [messages, draft, status, queued]);

  const send = (text: string) => {
    const t = text.trim();
    if (!t) return;
    if (!streamingRef.current) {
      setInput("");
      void runTurn(t);
    } else if (!queuedRef.current) {
      setQueued({ text: t, failed: false });
      setInput("");
      announce("Question queued. It sends when this answer finishes.");
    } else {
      return; // one question is already waiting
    }
    focusInput();
  };

  const editQueued = () => {
    const q = queuedRef.current;
    if (!q) return;
    setQueued(null);
    setInput((cur) => (cur.trim() ? `${cur.trimEnd()} ${q.text}` : q.text).slice(0, 2000));
    focusInput(true);
  };
  const removeQueued = () => {
    setQueued(null);
    announce("Queued question removed.");
    focusInput();
  };
  const sendQueuedNow = () => {
    const q = queuedRef.current;
    if (!q || streamingRef.current) return;
    setQueued(null);
    announce("Sending your queued question.");
    void runTurn(q.text, { fromQueue: true });
    focusInput();
  };

  const feedback = (m: ChatMessage, score: 0 | 1) => {
    setRated((r) => ({ ...r, [m.id]: score }));
    api(`/chats/${chatId}/messages/${m.id}/feedback`, { method: "POST", body: JSON.stringify({ score }) }).catch(() => {});
  };

  return (
    <section aria-label="Conversation" className="mx-auto flex w-full max-w-[720px] flex-1 flex-col px-4 sm:px-6">
      <div className="flex-1 space-y-8 pb-6 pt-8">
        {!loaded ? (
          <div className="space-y-8">
            <span className="sr-only">Loading…</span>
            {[0, 1].map((i) => (
              <div key={i} className="space-y-6" aria-hidden="true">
                <div className="flex justify-end">
                  <Skeleton className="h-10 w-2/5 bg-bubble" />
                </div>
                <div className="space-y-2">
                  <Skeleton className="h-4 w-full" />
                  <Skeleton className="h-4 w-[92%]" />
                  <Skeleton className="h-4 w-3/5" />
                </div>
              </div>
            ))}
          </div>
        ) : null}
        {messages.map((m) =>
          m.role === "user" ? (
            <div
              key={m.id}
              className="ml-auto max-w-[85%] whitespace-pre-wrap rounded-md bg-bubble px-4 py-3 text-ui text-ink"
            >
              {m.content}
            </div>
          ) : (
            <Answer
              key={m.id}
              m={m}
              onCite={setCitation}
              onFeedback={(s) => feedback(m, s)}
              rated={rated[m.id]}
              open={citation}
            />
          ),
        )}
        {streaming ? (
          <div>
            <p className="mb-2 text-meta font-semibold text-ink-2">Answer</p>
            <p aria-live="polite" className="flex items-center gap-2 text-meta text-ink-2">
              <span aria-hidden="true" className="size-2 shrink-0 animate-pulse-dot rounded-full bg-ink-3" />
              {status}
            </p>
            {draft ? (
              <p aria-hidden="true" className="mt-3 whitespace-pre-wrap font-serif text-read text-ink">
                {draft}
                <span className="ml-0.5 inline-block h-[1em] w-0.5 animate-caret bg-ink align-[-2px]" />
              </p>
            ) : null}
          </div>
        ) : null}
        {error ? (
          <Alert tone="danger" role="alert">
            <p>{error}</p>
          </Alert>
        ) : null}
        {queued ? (
          <div className="ml-auto max-w-[85%]">
            <div className="whitespace-pre-wrap rounded-md border border-line bg-canvas px-4 py-3 text-ui text-ink-2">
              {queued.text}
            </div>
            <p className="mt-1 flex flex-wrap items-center justify-end gap-x-1 text-caption text-ink-3">
              {queued.failed ? (
                <>
                  <span>Not sent because the previous answer failed.</span>
                  {!streaming ? <QueueAction onClick={sendQueuedNow}>Send now</QueueAction> : null}
                </>
              ) : (
                <span>Sends when this answer finishes</span>
              )}
              <span aria-hidden="true">·</span>
              <QueueAction onClick={editQueued}>Edit</QueueAction>
              <span aria-hidden="true">·</span>
              <QueueAction onClick={removeQueued}>Remove</QueueAction>
            </p>
          </div>
        ) : null}
        <div ref={bottom} />
      </div>

      <div className="sticky bottom-0 z-20 bg-canvas pb-[max(1rem,env(safe-area-inset-bottom))] before:pointer-events-none before:absolute before:inset-x-0 before:bottom-full before:h-6 before:bg-[linear-gradient(to_bottom,transparent,var(--color-canvas))] before:content-[''] sm:pb-4">
        {scope}
        <div className="mb-3 flex gap-2 overflow-x-auto sm:flex-wrap sm:overflow-visible">
          {PRESETS.map((p) => (
            <button
              key={p}
              type="button"
              onClick={() => send(p)}
              disabled={queued !== null && (!queued.failed || streaming)}
              className="h-10 shrink-0 whitespace-nowrap rounded-sm border border-line bg-canvas px-3 text-meta text-ink-2 transition-colors duration-120 ease-standard hover:bg-hover hover:text-ink disabled:cursor-not-allowed disabled:bg-sunken disabled:text-ink-3 disabled:hover:bg-sunken md:h-8"
            >
              {p}
            </button>
          ))}
        </div>
        <form
          className="flex min-h-[52px] items-center gap-2 rounded-lg border border-line-strong bg-canvas pl-4 pr-2 focus-within:border-ink focus-within:ring-1 focus-within:ring-ink"
          onSubmit={(e) => {
            e.preventDefault();
            send(input);
          }}
        >
          <input
            ref={inputEl}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            maxLength={2000}
            placeholder={
              streaming ? (narrow ? "Ask a follow-up…" : "Ask a follow-up. It sends when this answer finishes.") : "Ask about this proceeding…"
            }
            aria-label="Your question"
            className="min-w-0 flex-1 bg-transparent text-ui text-ink outline-none placeholder:text-ink-3"
          />
          {streaming ? (
            <Button type="button" variant="secondary" size="sm" className="h-9 min-w-[5.75rem]" onClick={() => void stop()} disabled={stopping}>
              {stopping ? "Stopping…" : "Stop"}
            </Button>
          ) : null}
          <Button
            type="submit"
            variant={streaming ? "secondary" : "primary"}
            size="sm"
            className="h-9"
            disabled={!input.trim() || (streaming && queued !== null)}
          >
            <ArrowUpIcon />
            {streaming ? "Ask next" : "Ask"}
          </Button>
        </form>
        <p className="mt-2 text-center text-caption text-ink-3">
          {queued && !queued.failed ? (
            "One question is waiting."
          ) : (
            <>
              Check each citation before relying on it.
              <span className="max-sm:hidden"> Enter to {streaming ? "queue" : "send"}.</span>
            </>
          )}
        </p>
        <div role="status" aria-live="polite" className="sr-only">
          {announcement}
        </div>
      </div>

      {citation ? <CitationPanel citation={citation} onClose={() => setCitation(null)} /> : null}
    </section>
  );
}
