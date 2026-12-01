"use client";

import Link from "next/link";
import { use, useEffect, useRef, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { ChatPanel } from "@/components/ChatPanel";
import { CoverageButton } from "@/components/CoverageButton";
import { ASIDE_ID, DocumentsPanel, panelHeading } from "@/components/DocumentsPanel";
import { ScopeRow } from "@/components/ScopeRow";
import { Alert } from "@/components/ui/Alert";
import { buttonClass } from "@/components/ui/Button";
import { FileIcon } from "@/components/ui/icons";
import { Skeleton } from "@/components/ui/Skeleton";
import { api, ApiError, type CaseSummary, type Chat } from "@/lib/api";
import { useCaseSync } from "@/lib/use-case-sync";
import { useBelowXl } from "@/lib/use-below-xl";
import { useRequireUser } from "@/lib/use-user";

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
  const stateBtn = useRef<HTMLButtonElement>(null);
  const wasOpen = useRef(false);
  const asideRef = useRef<HTMLElement>(null);
  const returnTo = useRef<HTMLElement | null>(null);
  const sync = useCaseSync(chat?.case_id);
  const belowXl = useBelowXl();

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

  // Drawer (below xl): Escape closes; opening lands on the first section heading and closing
  // returns focus to whatever opened it.
  useEffect(() => {
    if (contextOpen) {
      wasOpen.current = true;
      let r2 = 0;
      const r1 = requestAnimationFrame(() => {
        r2 = requestAnimationFrame(() => panelHeading()?.focus({ preventScroll: true }));
      });
      const onKey = (e: KeyboardEvent) => {
        if (e.key === "Escape" && !document.querySelector('[aria-label="Source"]')) setContextOpen(false);
      };
      document.addEventListener("keydown", onKey);
      return () => {
        cancelAnimationFrame(r1);
        cancelAnimationFrame(r2);
        document.removeEventListener("keydown", onKey);
      };
    }
    if (wasOpen.current) {
      wasOpen.current = false;
      (returnTo.current?.isConnected ? returnTo.current : stateBtn.current)?.focus();
      returnTo.current = null;
    }
  }, [contextOpen]);

  // Wide screens scroll the panel to its first section; narrower ones open the drawer on it.
  // The two animation frames let a closing source panel restore its own focus first.
  function showDocuments(invoker: HTMLElement | null) {
    window.dispatchEvent(new Event("kb:show-documents"));
    if (window.matchMedia("(min-width: 80rem)").matches) {
      const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      asideRef.current?.scrollTo({ top: 0, behavior: reduce ? "auto" : "smooth" });
      requestAnimationFrame(() =>
        requestAnimationFrame(() => panelHeading()?.focus({ preventScroll: true })),
      );
    } else {
      returnTo.current = invoker;
      setContextOpen(true);
    }
  }

  const hasCase = !!chat?.case_id;
  const context = hasCase ? (
    <>
      {contextOpen ? (
        <div aria-hidden="true" className="fixed inset-0 z-40 bg-scrim xl:hidden" onClick={() => setContextOpen(false)} />
      ) : null}
      <DocumentsPanel
        chatId={id}
        sync={sync}
        theCase={theCase}
        open={contextOpen}
        onClose={() => setContextOpen(false)}
        asideRef={asideRef}
        closeRef={closeBtn}
      />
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
          {hasCase && theCase ? (
            <div className="shrink-0">
              <CoverageButton
                sync={sync}
                controls={ASIDE_ID}
                expanded={belowXl ? contextOpen : undefined}
                onShow={showDocuments}
                buttonRef={stateBtn}
              />
            </div>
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
            <ChatPanel chatId={chat.id} scope={<ScopeRow sync={sync} onGetMissing={showDocuments} />} />
          </div>
        ) : (
          <ConversationSkeleton />
        )}
      </div>
    </AppShell>
  );
}
