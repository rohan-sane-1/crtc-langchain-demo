"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { ChatSearchField, ChatSearchResults, useChatSearch, useSearchIds } from "@/components/ChatSearch";
import { Alert } from "@/components/ui/Alert";
import { buttonClass } from "@/components/ui/Button";
import { fmtDateTime, fullDateTime } from "@/components/ui/format";
import { Skeleton } from "@/components/ui/Skeleton";
import { api, type Chat } from "@/lib/api";
import { useRequireUser } from "@/lib/use-user";

export default function HomePage() {
  const user = useRequireUser();
  const [chats, setChats] = useState<Chat[] | null>(null);
  const [failed, setFailed] = useState(false);
  const search = useChatSearch();
  const resultsId = useSearchIds();

  useEffect(() => {
    if (user)
      api<Chat[]>("/chats")
        .then(setChats)
        .catch(() => setFailed(true));
  }, [user]);

  const loading = chats === null && !failed;
  const hasChats = chats !== null && chats.length > 0;

  return (
    <AppShell user={user}>
      <div className="sticky top-0 z-20 flex h-14 items-center justify-between gap-3 border-b border-line bg-canvas px-6">
        <h1 className="text-title font-semibold">Your chats</h1>
        {hasChats ? (
          <Link href="/cases" className={buttonClass("secondary", "sm")}>
            Browse CRTC proceedings
          </Link>
        ) : null}
      </div>

      <div className="mx-auto max-w-[880px] px-6 py-8">
        {failed ? (
          <Alert tone="danger" role="alert">
            Could not load your chats. Reload the page to try again.
          </Alert>
        ) : !user || loading ? (
          <div className="rounded-md border border-line bg-canvas">
            <span className="sr-only">Loading…</span>
            {[0, 1, 2, 3, 4].map((i) => (
              <div key={i} className="flex h-14 items-center justify-between border-b border-line px-4 last:border-0">
                <Skeleton className="h-4 w-2/5" />
                <Skeleton className="h-4 w-16" />
              </div>
            ))}
          </div>
        ) : hasChats && search.active ? (
          <>
            <ChatSearchField search={search} resultsId={resultsId} className="mb-4" shortcut />
            <ChatSearchResults search={search} id={resultsId} />
          </>
        ) : chats && chats.length === 0 ? (
          <div className="mx-auto mt-16 max-w-[480px]">
            <p className="text-meta text-ink-3">No chats yet.</p>
            <p className="mt-2 font-serif text-display font-semibold text-ink">Ask the public record.</p>
            <p className="mt-3 text-ui text-ink-2">
              Choose a CRTC proceeding. Copilot checks its documents, adds new ones it can read, and answers with
              numbered citations to the exact passage.
            </p>
            <div className="mt-6 flex gap-3">
              <Link href="/cases" className={buttonClass("primary")}>
                Browse CRTC proceedings
              </Link>
            </div>
          </div>
        ) : (
          <>
            <ChatSearchField search={search} resultsId={resultsId} className="mb-4" shortcut />
            <ul className="rounded-md border border-line bg-canvas">
              {chats?.map((c) => (
                <li key={c.id} className="border-b border-line last:border-0">
                  <Link
                    href={`/chat/${c.id}`}
                    className="flex h-14 items-center justify-between gap-4 px-4 transition-colors duration-120 ease-standard hover:bg-hover"
                  >
                    <span className="truncate text-ui font-medium text-ink">{c.title}</span>
                    <span className="shrink-0 text-meta tabular-nums text-ink-3" title={fullDateTime(c.updated_at)}>
                      {fmtDateTime(c.updated_at)}
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
    </AppShell>
  );
}
