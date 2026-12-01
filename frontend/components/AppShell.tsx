"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { api, type Chat, type User } from "@/lib/api";
import { ChatSearchField, ChatSearchResults, useChatSearch, useSearchIds } from "@/components/ChatSearch";
import { BrandLogo } from "@/components/ui/BrandLogo";
import { Button, IconButton, buttonClass } from "@/components/ui/Button";
import { FileIcon, LogOutIcon, MenuIcon, PlusIcon, SearchIcon } from "@/components/ui/icons";
import { Skeleton } from "@/components/ui/Skeleton";

const rowBase =
  "relative flex h-8 items-center gap-3 rounded-sm px-3 text-ui transition-colors duration-120 ease-standard";
const rowIdle = "text-ink-2 hover:bg-hover hover:text-ink";
const rowActive = "bg-canvas font-medium text-ink";

function ActiveBar() {
  return <span aria-hidden="true" className="absolute left-0 top-1/2 h-4 w-0.5 -translate-y-1/2 bg-accent" />;
}

export function AppShell({
  user,
  children,
  context,
  mainClassName = "",
}: {
  user: User | null;
  children: ReactNode;
  context?: ReactNode;
  mainClassName?: string;
}) {
  const router = useRouter();
  const pathname = usePathname();
  const [navOpen, setNavOpen] = useState(false);
  const [recent, setRecent] = useState<Chat[] | null>(null);
  const menuBtn = useRef<HTMLButtonElement>(null);
  const railRef = useRef<HTMLElement>(null);
  const wasOpen = useRef(false);
  const search = useChatSearch();
  const resultsId = useSearchIds();
  // The "Your chats" page has its own search; the sidebar one would duplicate it there.
  const sidebarSearch = pathname !== "/";

  // Sidebar recent chats: only after the user is known; refetch on route change.
  useEffect(() => {
    if (!user) return;
    let cancelled = false;
    api<Chat[]>("/chats")
      .then((c) => !cancelled && setRecent(c.slice(0, 20)))
      .catch(() => !cancelled && setRecent((r) => r ?? []));
    return () => {
      cancelled = true;
    };
  }, [user, pathname]);

  // Close the nav drawer on route change.
  useEffect(() => {
    setNavOpen(false);
  }, [pathname]);

  // Escape closes; focus moves in on open and back to the menu button on close.
  useEffect(() => {
    if (navOpen) {
      wasOpen.current = true;
      railRef.current?.querySelector<HTMLElement>("a")?.focus();
      const onKey = (e: KeyboardEvent) => e.key === "Escape" && setNavOpen(false);
      document.addEventListener("keydown", onKey);
      return () => document.removeEventListener("keydown", onKey);
    }
    if (wasOpen.current) {
      wasOpen.current = false;
      menuBtn.current?.focus();
    }
  }, [navOpen]);

  async function logout() {
    await api("/auth/logout", { method: "POST" });
    router.replace("/login");
  }

  const navItems = [
    { href: "/", label: "Chats", active: pathname === "/", icon: <FileIcon /> },
    {
      href: "/cases",
      label: "Proceedings",
      active: pathname.startsWith("/cases"),
      icon: <SearchIcon />,
    },
  ];

  return (
    <div
      className={`relative grid h-dvh grid-rows-[56px_minmax(0,1fr)] overflow-hidden lg:grid-cols-[256px_minmax(0,1fr)] lg:grid-rows-[minmax(0,1fr)] ${
        context ? "xl:grid-cols-[256px_minmax(0,1fr)_360px]" : ""
      }`}
    >
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:left-2 focus:top-2 focus:z-[70] focus:rounded-sm focus:bg-canvas focus:px-3 focus:py-2 focus:text-ui focus:text-ink focus:shadow-overlay"
      >
        Skip to main content
      </a>

      <header className="flex items-center gap-3 border-b border-line bg-canvas px-2 lg:hidden">
        <IconButton ref={menuBtn} aria-label="Open navigation" aria-expanded={navOpen} onClick={() => setNavOpen(true)}>
          <MenuIcon size={20} />
        </IconButton>
        <BrandLogo className="h-5" />
        <span className="border-l border-line pl-3 text-ui font-semibold text-ink">Proceeding Copilot</span>
      </header>

      {navOpen ? (
        <div aria-hidden="true" className="fixed inset-0 z-40 bg-scrim lg:hidden" onClick={() => setNavOpen(false)} />
      ) : null}

      <aside
        ref={railRef}
        aria-label="Sidebar"
        className={`flex min-h-0 flex-col border-r border-line bg-sunken ${
          navOpen
            ? "max-lg:fixed max-lg:inset-y-0 max-lg:left-0 max-lg:z-50 max-lg:w-[280px] max-lg:shadow-overlay"
            : "max-lg:hidden"
        }`}
      >
        <Link href="/" className="flex h-14 shrink-0 items-center gap-3 px-4">
          <BrandLogo className="h-5" />
          <span className="border-l border-line pl-3 text-meta font-semibold leading-4 text-ink">
            Proceeding Copilot
          </span>
        </Link>

        <div className="px-4 pb-3">
          {/* The chat is created when a proceeding is selected, so no empty chat is left behind. */}
          <Link href="/cases" className={`${buttonClass("secondary")} w-full`}>
            <PlusIcon />
            New chat
          </Link>
        </div>

        <nav aria-label="Primary" className="px-2">
          <ul className="space-y-0.5">
            {navItems.map((n) => (
              <li key={n.href}>
                <Link
                  href={n.href}
                  aria-current={n.active ? "page" : undefined}
                  className={`${rowBase} ${n.active ? rowActive : rowIdle}`}
                >
                  {n.active ? <ActiveBar /> : null}
                  {n.icon}
                  {n.label}
                </Link>
              </li>
            ))}
          </ul>
        </nav>

        <div className="min-h-0 flex-1 overflow-y-auto px-2">
          {sidebarSearch ? (
            <ChatSearchField search={search} resultsId={resultsId} className="mx-1 mt-4" shortcut />
          ) : null}
          {sidebarSearch && search.active ? (
            <>
              <h2 className="px-3 pb-1 pt-4 text-caption font-medium text-ink-2">Search results</h2>
              <ChatSearchResults
                search={search}
                id={resultsId}
                dense
                activeId={pathname.startsWith("/chat/") ? pathname.slice(6) : undefined}
              />
            </>
          ) : (
            <>
              <h2 className="px-3 pb-1 pt-4 text-caption font-medium text-ink-2">Recent</h2>
              {recent === null ? (
                <div className="space-y-2 px-3 pt-1">
                  {[0, 1, 2, 3].map((i) => (
                    <Skeleton key={i} className="h-4 w-full" />
                  ))}
                </div>
              ) : (
                <ul className="space-y-0.5">
                  {recent.map((c) => {
                    const active = pathname === `/chat/${c.id}`;
                    return (
                      <li key={c.id}>
                        <Link
                          href={`/chat/${c.id}`}
                          title={c.title}
                          aria-current={active ? "page" : undefined}
                          className={`${rowBase} ${active ? rowActive : rowIdle}`}
                        >
                          {active ? <ActiveBar /> : null}
                          <span className="truncate">{c.title}</span>
                        </Link>
                      </li>
                    );
                  })}
                </ul>
              )}
            </>
          )}
        </div>

        <div className="flex h-14 shrink-0 items-center gap-2 border-t border-line px-4">
          {user ? (
            <>
              <span
                aria-hidden="true"
                className="flex size-6 shrink-0 items-center justify-center rounded-full border border-line bg-canvas text-caption text-ink-2"
              >
                {user.email.charAt(0).toUpperCase()}
              </span>
              <span className="min-w-0 flex-1 truncate text-meta text-ink-2" title={user.email}>
                {user.email}
              </span>
              <Button variant="ghost" size="sm" onClick={logout}>
                <LogOutIcon />
                Log out
              </Button>
            </>
          ) : (
            <>
              <Skeleton className="size-6 rounded-full" />
              <Skeleton className="h-4 flex-1" />
            </>
          )}
        </div>
      </aside>

      <main
        id="main"
        tabIndex={-1}
        className={`relative min-w-0 scroll-pt-14 overflow-y-auto outline-none ${mainClassName}`}
      >
        {children}
      </main>

      {context}
    </div>
  );
}
