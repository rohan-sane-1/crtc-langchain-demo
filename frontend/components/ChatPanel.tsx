"use client";

import { Fragment, useCallback, useEffect, useRef, useState } from "react";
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

const PRESETS = [
  "Main themes in this case",
  "Industry positions (who argues what)",
  "Anything that relates to Rogers?",
  "What did the CRTC decide?",
];

type Progress = { done: number; total: number; current: string | null };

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

export function ChatPanel({ chatId, onTurnDone }: { chatId: string; onTurnDone?: () => void }) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [streaming, setStreaming] = useState(false);
  const [status, setStatus] = useState<string | null>(null);
  const [progress, setProgress] = useState<Progress | null>(null);
  const [draft, setDraft] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [input, setInput] = useState("");
  const [citation, setCitation] = useState<Citation | null>(null);
  const [rated, setRated] = useState<Record<string, 0 | 1>>({});
  const opened = useRef(false);
  const bottom = useRef<HTMLDivElement>(null);

  const runTurn = useCallback(
    async (body: { content?: string; open?: boolean }) => {
      setStreaming(true);
      setError(null);
      setDraft("");
      setStatus(body.open ? "Checking knowledge base…" : "Thinking…");
      setProgress(null);
      if (body.content) {
        setMessages((ms) => [
          ...ms,
          { id: `local-${Date.now()}`, role: "user", content: body.content!, structured: null, run_id: null, created_at: "" },
        ]);
      }
      const onEvent = (e: ChatEvent) => {
        switch (e.event) {
          case "token":
            setDraft((d) => d + e.data.text);
            break;
          case "tool_start":
            setDraft("");
            setStatus(e.data.label);
            break;
          case "tool_end":
            setProgress(null);
            break;
          case "status":
            setStatus(e.data.label);
            break;
          case "progress":
            if (e.data.total > 0) setProgress({ done: e.data.done, total: e.data.total, current: e.data.current });
            break;
          case "final":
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
          case "error":
            setError(e.data.message);
            break;
        }
      };
      let ended = false; // a "final", "error" or "skip" event arrived
      const track = (e: ChatEvent) => {
        if (e.event === "final" || e.event === "error" || e.event === "skip") ended = true;
        onEvent(e);
      };
      try {
        await postSSE(`/chats/${chatId}/messages`, body, track);
        if (!ended) setError("The answer did not arrive. Reload to see it, if it finished.");
      } catch (e) {
        if (!(body.open && e instanceof ApiError && e.status === 409)) {
          setError(e instanceof ApiError ? e.message : "Connection lost. Reload to see the answer, if it finished.");
        }
      } finally {
        setStreaming(false);
        setStatus(null);
        setProgress(null);
        setDraft("");
        onTurnDone?.();
      }
    },
    [chatId, onTurnDone],
  );

  useEffect(() => {
    api<ChatMessage[]>(`/chats/${chatId}/messages`)
      .then((ms) => {
        setMessages(ms);
        setLoaded(true);
        if (ms.length === 0 && !opened.current) {
          opened.current = true;
          void runTurn({ open: true });
        }
      })
      .catch((e) => {
        setLoaded(true);
        setError(e instanceof ApiError ? `Could not load earlier messages: ${e.message}` : "Could not load earlier messages.");
      });
  }, [chatId, runTurn]);

  useEffect(() => {
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    bottom.current?.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "end" });
  }, [messages, draft, status]);

  const send = (text: string) => {
    const t = text.trim();
    if (!t || streaming) return;
    setInput("");
    void runTurn({ content: t });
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
            {progress ? (
              <div className="mt-2 flex items-center gap-3">
                <div className="h-[3px] w-40 shrink-0 bg-sunken" aria-hidden="true">
                  <div
                    className="h-full bg-ink transition-[width] duration-150 ease-standard"
                    style={{ width: `${Math.min(100, (progress.done / progress.total) * 100)}%` }}
                  />
                </div>
                <span className="min-w-0 truncate text-meta tabular-nums text-ink-3" title={progress.current ?? undefined}>
                  {progress.done}/{progress.total}
                  {progress.current ? ` · ${progress.current}` : ""}
                </span>
              </div>
            ) : null}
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
        <div ref={bottom} />
      </div>

      <div className="sticky bottom-0 z-20 bg-canvas pb-[max(1rem,env(safe-area-inset-bottom))] before:pointer-events-none before:absolute before:inset-x-0 before:bottom-full before:h-6 before:bg-[linear-gradient(to_bottom,transparent,var(--color-canvas))] before:content-[''] sm:pb-4">
        <div className="mb-3 flex gap-2 overflow-x-auto sm:flex-wrap sm:overflow-visible">
          {PRESETS.map((p) => (
            <button
              key={p}
              type="button"
              onClick={() => send(p)}
              disabled={streaming}
              className="h-10 shrink-0 whitespace-nowrap rounded-sm border border-line bg-canvas px-3 text-meta text-ink-2 transition-colors duration-120 ease-standard hover:bg-hover hover:text-ink disabled:cursor-not-allowed disabled:bg-transparent disabled:text-ink-4 disabled:hover:bg-transparent md:h-8"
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
            value={input}
            onChange={(e) => setInput(e.target.value)}
            maxLength={2000}
            disabled={streaming}
            placeholder="Ask about this proceeding…"
            aria-label="Your question"
            className="min-w-0 flex-1 bg-transparent text-ui text-ink outline-none placeholder:text-ink-3 disabled:cursor-not-allowed"
          />
          <Button type="submit" variant="primary" size="sm" className="h-9" disabled={streaming || !input.trim()}>
            <ArrowUpIcon />
            Ask
          </Button>
        </form>
        <p className="mt-2 text-center text-caption text-ink-3">
          Copilot searches this proceeding&apos;s synced documents. Check each citation before relying on it. Enter to
          send.
        </p>
      </div>

      {citation ? <CitationPanel citation={citation} onClose={() => setCitation(null)} /> : null}
    </section>
  );
}
