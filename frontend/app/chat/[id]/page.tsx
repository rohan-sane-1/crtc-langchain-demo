"use client";

import Link from "next/link";
import { use, useEffect, useRef, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { ChatPanel } from "@/components/ChatPanel";
import { KnowledgeBase } from "@/components/KnowledgeBase";
import { Alert } from "@/components/ui/Alert";
import { Button, buttonClass } from "@/components/ui/Button";
import { ExternalLinkIcon, FileIcon, XIcon } from "@/components/ui/icons";
import { Skeleton } from "@/components/ui/Skeleton";
import { api, ApiError, type CaseSummary, type Chat } from "@/lib/api";
import { safeHref } from "@/lib/safe-url";
import { useRequireUser } from "@/lib/use-user";

const ASIDE_ID = "context-panel";

function ConversationSkeleton() {
  return (
    <div className="mx-auto w-full max-w-[720px] flex-1 space-y-8 px-4 pt-8 sm:px-6">
      {[0, 1].map((i) => (
        <div key={i} className="space-y-6">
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
  );
}

export default function ChatPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const user = useRequireUser();
  const [chat, setChat] = useState<Chat | null>(null);
  const [notFound, setNotFound] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [caseError, setCaseError] = useState<string | null>(null);
  const [theCase, setTheCase] = useState<CaseSummary | null>(null);
  const [contextOpen, setContextOpen] = useState(false);
  const closeBtn = useRef<HTMLButtonElement>(null);
  const docsBtn = useRef<HTMLButtonElement>(null);
  const wasOpen = useRef(false);

  useEffect(() => {
    if (!user) return;
    api<Chat>(`/chats/${id}`)
      .then(setChat)
      .catch((e) => {
        if (e instanceof ApiError && e.status === 404) setNotFound(true);
        else setLoadError(e instanceof Error ? e.message : "Could not load this chat");
      });
  }, [user, id]);

  useEffect(() => {
    if (chat?.case_id)
      api<CaseSummary>(`/cases/${chat.case_id}`)
        .then(setTheCase)
        .catch((e) => setCaseError(e instanceof Error ? e.message : "Could not load the proceeding"));
  }, [chat?.case_id]);

  // Drawer (below xl): Escape closes, focus moves in and returns to the Documents button.
  useEffect(() => {
    if (contextOpen) {
      wasOpen.current = true;
      closeBtn.current?.focus();
      const onKey = (e: KeyboardEvent) => {
        if (e.key === "Escape" && !document.querySelector('[aria-label="Source"]')) setContextOpen(false);
      };
      document.addEventListener("keydown", onKey);
      return () => document.removeEventListener("keydown", onKey);
    }
    if (wasOpen.current) {
      wasOpen.current = false;
      docsBtn.current?.focus();
    }
  }, [contextOpen]);

  const hasCase = !!chat?.case_id;
  const caseHref = safeHref(theCase?.source_url ?? null);

  const context = hasCase ? (
    <>
      {contextOpen ? (
        <div aria-hidden="true" className="fixed inset-0 z-40 bg-scrim xl:hidden" onClick={() => setContextOpen(false)} />
      ) : null}
      <aside
        id={ASIDE_ID}
        aria-label="Case and documents"
        className={`min-h-0 bg-canvas max-xl:fixed max-xl:inset-y-0 max-xl:right-0 max-xl:z-50 max-xl:w-full max-xl:overflow-y-auto max-xl:shadow-overlay sm:max-xl:w-[400px] xl:static xl:block xl:overflow-y-auto xl:border-l xl:border-line ${
          contextOpen ? "" : "max-xl:hidden"
        }`}
      >
        <div className="flex h-14 items-center justify-between border-b border-line px-5">
          <h2 className="text-meta font-semibold text-ink-2">Case</h2>
          <Button
            ref={closeBtn}
            variant="ghost"
            size="sm"
            aria-label="Close documents"
            className="xl:hidden"
            onClick={() => setContextOpen(false)}
          >
            <XIcon />
            Close
          </Button>
        </div>
        <div className="border-b border-line px-5 py-4">
          {theCase ? (
            <>
              <p className="text-meta font-medium tabular-nums text-ink-2">{theCase.notice_number}</p>
              {/* upstream text: plain text node only */}
              <p className="mt-1 font-serif text-ui text-ink">{theCase.title}</p>
              {caseHref ? (
                <a
                  href={caseHref}
                  target="_blank"
                  rel="noopener noreferrer"
                  className={buttonClass("ghost", "sm", "-ml-3 mt-2")}
                >
                  View on CRTC site
                  <ExternalLinkIcon />
                </a>
              ) : null}
            </>
          ) : (
            <div className="space-y-2">
              <Skeleton className="h-4 w-24" />
              <Skeleton className="h-4 w-full" />
            </div>
          )}
        </div>
        {chat && theCase ? <KnowledgeBase caseId={chat.case_id as string} sourceUrl={theCase.source_url} /> : null}
        <p className="px-5 py-4 text-caption text-ink-3">
          Thread id: <span className="select-all tabular-nums">{chat?.id}</span>
        </p>
      </aside>
    </>
  ) : undefined;

  return (
    <AppShell user={user} context={context} mainClassName="scroll-pb-40">
      {chat ? <title>{`${chat.title} · CRTC Proceeding Copilot`}</title> : null}
      <div className="flex min-h-full flex-col">
        <div className="sticky top-0 z-20 flex h-14 shrink-0 items-center gap-3 border-b border-line bg-canvas px-6">
          <div className="min-w-0 flex-1">
            {loadError || caseError ? null : !user || (!chat && !notFound) || (hasCase && !theCase) ? (
              <Skeleton className="h-5 w-[280px] max-w-full" />
            ) : notFound ? null : hasCase && theCase ? (
              <h1 className="truncate" title={`${theCase.notice_number} · ${theCase.title ?? ""}`}>
                <span className="text-meta font-medium tabular-nums text-ink-2">{theCase.notice_number}</span>
                <span aria-hidden="true" className="text-ink-4">
                  {" · "}
                </span>
                {/* upstream text: plain text node only */}
                <span className="text-ui font-semibold text-ink">{theCase.title}</span>
              </h1>
            ) : (
              <h1 className="truncate text-ui font-semibold text-ink">{chat?.title}</h1>
            )}
          </div>
          <div id="kb-status-slot" className="shrink-0" />
          {hasCase ? (
            <Button
              ref={docsBtn}
              variant="ghost"
              size="sm"
              className="xl:hidden"
              aria-expanded={contextOpen}
              aria-controls={ASIDE_ID}
              onClick={() => setContextOpen(true)}
            >
              <FileIcon />
              Documents
            </Button>
          ) : null}
        </div>

        {loadError || caseError ? (
          <div className="mx-auto mt-24 max-w-[440px] px-6">
            <Alert tone="danger" role="alert">
              <p>
                {loadError ? "Could not load this chat" : "Could not load this chat's proceeding"}:{" "}
                {loadError ?? caseError}. Reload the page to try again.
              </p>
            </Alert>
          </div>
        ) : notFound ? (
          <div className="mx-auto mt-24 max-w-[440px] px-6">
            <p className="text-page font-semibold">Chat not found.</p>
            <p className="mt-2 text-ui text-ink-2">It may have been deleted, or the link is wrong.</p>
            <Link href="/" className={buttonClass("secondary", "md", "mt-6")}>
              Back to your chats
            </Link>
          </div>
        ) : !user || !chat ? (
          <ConversationSkeleton />
        ) : !chat.case_id ? (
          <div className="mx-auto mt-24 max-w-[440px] px-6">
            <div className="flex size-10 items-center justify-center rounded-md bg-sunken text-ink-3">
              <FileIcon size={20} />
            </div>
            <p className="mt-4 text-page font-semibold">Which proceeding is this chat about?</p>
            <p className="mt-2 text-ui text-ink-2">
              Copilot answers from one proceeding&apos;s public record at a time. You can&apos;t change it later.
            </p>
            <Link href={`/cases?chat=${chat.id}`} className={buttonClass("primary", "md", "mt-6")}>
              Choose a CRTC proceeding for this chat
            </Link>
          </div>
        ) : theCase ? (
          <div className="flex flex-1 flex-col">
            <ChatPanel chatId={chat.id} />
          </div>
        ) : (
          <ConversationSkeleton />
        )}
      </div>
    </AppShell>
  );
}
