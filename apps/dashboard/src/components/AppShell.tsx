"use client";

import React, { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  CheckSquare,
  Command,
  FileSpreadsheet,
  FileText,
  Globe,
  History,
  LayoutDashboard,
  LogOut,
  Menu,
  MessageSquare,
  Moon,
  Receipt,
  Settings,
  Shield,
  Sun,
  Users,
  Wallet,
  X,
} from "lucide-react";
import { useTranslations } from "next-intl";

import {
  ApiError,
  apiFetch,
  type ApprovalTaskRecord,
  type AuthStatus,
  type ExceptionItemRecord,
} from "@/lib/api";
import { getNavItemsForRole, NAV_ITEMS, ROLE_LABELS, type NavKey } from "@/lib/rbac";
import { HisabMark } from "./HisabMark";
import { CopilotDrawer } from "./CopilotDrawer";
import { ModeBanner } from "./ModeBanner";
import { useTheme } from "./ThemeProvider";
import { useAppLocale } from "./LocaleProvider";
import { DashboardSkeleton } from "./ui/WorkspacePrimitives";

const ICON_MAP: Record<NavKey, React.ComponentType<{ className?: string }>> = {
  overview: LayoutDashboard,
  parties: Users,
  invoices: FileText,
  payments: Wallet,
  imports: FileSpreadsheet,
  approvals: CheckSquare,
  exceptions: AlertCircle,
  notifications: MessageSquare,
  reports: Receipt,
  users: Shield,
  audit: History,
  settings: Settings,
};

const NAV_GROUPS: ReadonlyArray<{ label: string; keys: readonly NavKey[] }> = [
  { label: "Desk", keys: ["overview"] },
  { label: "Ledger & Sync", keys: ["parties", "invoices", "payments", "imports"] },
  { label: "Collections & Risk", keys: ["approvals", "notifications", "exceptions"] },
  { label: "Control & Audit", keys: ["reports", "users", "audit", "settings"] },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const queryClient = useQueryClient();
  const tNav = useTranslations("nav");
  const tAuth = useTranslations("auth");
  const tCommon = useTranslations("common");
  const tApp = useTranslations("app");
  const { theme, toggleTheme } = useTheme();
  const { locale, toggleLocale } = useAppLocale();
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [quickOpen, setQuickOpen] = useState(false);
  const [quickFilter, setQuickFilter] = useState("");

  const { data, isLoading, error } = useQuery<AuthStatus, ApiError>({
    queryKey: ["auth", "me"],
    queryFn: () => apiFetch<AuthStatus>("/auth/me"),
    retry: false,
  });

  const canSeeApprovals = Boolean(
    data?.authenticated && ["owner_admin", "supervisor_approver"].includes(data.user.role),
  );
  const canSeeExceptions = Boolean(
    data?.authenticated &&
      ["owner_admin", "accounts_manager", "accounts_staff", "supervisor_approver"].includes(
        data.user.role,
      ),
  );

  const { data: pendingApprovals = [] } = useQuery<ApprovalTaskRecord[]>({
    queryKey: ["approvals", "nav-badge"],
    queryFn: () => apiFetch<ApprovalTaskRecord[]>("/approvals?decision=pending"),
    enabled: canSeeApprovals,
    staleTime: 30_000,
  });

  const { data: openExceptions = [] } = useQuery<ExceptionItemRecord[]>({
    queryKey: ["exceptions", "nav-badge"],
    queryFn: () => apiFetch<ExceptionItemRecord[]>("/exceptions?status=open"),
    enabled: canSeeExceptions,
    staleTime: 30_000,
  });

  const badgeCountByKey: Partial<Record<NavKey, number>> = {
    approvals: pendingApprovals.length,
    exceptions: openExceptions.length,
  };

  useEffect(() => {
    if (!isLoading && (error || !data?.authenticated)) {
      router.replace("/login");
    }
  }, [isLoading, error, data, router]);

  useEffect(() => {
    setMobileNavOpen(false);
  }, [pathname]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setQuickOpen((prev) => !prev);
      } else if (e.key === "Escape") {
        setQuickOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const navItems = useMemo(
    () => (data?.authenticated ? getNavItemsForRole(data.user.role) : []),
    [data],
  );
  const navByKey = useMemo(() => new Map(navItems.map((i) => [i.key, i])), [navItems]);

  if (isLoading || !data?.authenticated) {
    return (
      <div className="flex min-h-screen bg-background text-foreground">
        <aside className="hidden w-60 shrink-0 flex-col border-r border-white/10 bg-rail text-rail-foreground md:flex">
          <div className="border-b border-white/10 px-4 py-4">
            <div className="flex items-center gap-2.5">
              <HisabMark className="h-8 w-8 shrink-0" />
              <div className="text-sm font-bold tracking-tight">{tApp("name")}</div>
            </div>
          </div>
          <div className="px-4 pt-4 text-xs text-white/75">{tCommon("loading")}</div>
        </aside>
        <div className="flex min-w-0 flex-1 flex-col">
          <div className="h-9 border-b border-border bg-surface-subtle" aria-hidden="true" />
          <header className="flex h-13 items-center justify-between border-b border-border bg-card/90 px-4 py-2 md:px-6">
            <span className="text-xs font-semibold text-muted-foreground">{tApp("name")}</span>
          </header>
          <main className="mx-auto w-full max-w-[1380px] flex-1 p-4 md:p-7">
            <DashboardSkeleton />
          </main>
        </div>
      </div>
    );
  }

  const { user } = data;
  const activeNav = navItems.find((i) => i.href === pathname);
  const routeRule = NAV_ITEMS.find((i) => i.href === pathname);
  const routeAllowed = !routeRule || routeRule.roles.includes(user.role);

  const handleLogout = async () => {
    try {
      await apiFetch("/auth/logout", { method: "POST" });
    } finally {
      queryClient.clear();
      router.replace("/login");
    }
  };

  const quickResults = navItems.filter((item) => {
    const q = quickFilter.trim().toLowerCase();
    if (!q) return true;
    return tNav(item.key).toLowerCase().includes(q) || item.key.includes(q);
  });

  const renderRailContent = () => (
    <>
      <div className="border-b border-white/10 px-4 py-4">
        <div className="flex items-center gap-2.5">
          <HisabMark className="h-8 w-8 shrink-0" />
          <div className="min-w-0">
            <div className="truncate text-sm font-bold tracking-tight text-rail-foreground">
              {tApp("name")}
            </div>
            <div className="truncate text-[11px] text-white/75">{user.company_name}</div>
          </div>
        </div>
      </div>

      <nav className="flex-1 space-y-5 overflow-y-auto px-3 py-4" aria-label="Sidebar Navigation">
        {NAV_GROUPS.map((group) => {
          const items = group.keys
            .map((k) => navByKey.get(k))
            .filter((item): item is NonNullable<typeof item> => Boolean(item));
          if (items.length === 0) return null;
          return (
            <div key={group.label} className="space-y-1">
              <div className="px-2.5 pb-1 text-[10px] font-semibold uppercase tracking-[0.12em] text-white/70">
                {group.label}
              </div>
              {items.map((item) => {
                const Icon = ICON_MAP[item.key] || LayoutDashboard;
                const active = pathname === item.href;
                return (
                  <Link
                    key={item.key}
                    href={item.href}
                    className={`group flex items-center justify-between rounded-md px-2.5 py-2 text-[13px] font-medium transition-colors ${
                      active
                        ? "bg-white/12 text-white shadow-sm"
                        : "text-white/80 hover:bg-white/[0.06] hover:text-white"
                    }`}
                  >
                    <span className="flex items-center gap-2.5 truncate">
                      <Icon
                        className={`h-4 w-4 shrink-0 ${
                          active ? "text-[#E6A37E]" : "text-white/50 group-hover:text-white/80"
                        }`}
                      />
                      <span className="truncate">{tNav(item.key)}</span>
                    </span>
                    <span className="flex items-center gap-1.5 shrink-0">
                      {(badgeCountByKey[item.key] ?? 0) > 0 && (
                        <span className="ledger-nums rounded-full bg-[#A84321] px-1.5 py-0.5 font-mono text-[10px] font-bold leading-none text-white">
                          {badgeCountByKey[item.key]}
                        </span>
                      )}
                      {active && <span className="h-1.5 w-1.5 rounded-full bg-[#E6A37E]" />}
                    </span>
                  </Link>
                );
              })}
            </div>
          );
        })}
      </nav>

      <div className="border-t border-white/10 p-3.5 text-xs">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md bg-[#0F5C4D] font-mono text-xs font-bold text-white">
            {user.full_name.slice(0, 2).toUpperCase()}
          </div>
          <div className="min-w-0">
            <div className="truncate font-semibold text-rail-foreground">{user.full_name}</div>
            <div className="truncate text-[11px] text-white/75">{ROLE_LABELS[user.role]}</div>
          </div>
        </div>
      </div>
    </>
  );

  return (
    <div className="flex min-h-screen bg-background text-foreground">
      <aside className="hidden w-60 shrink-0 flex-col border-r border-white/10 bg-rail text-rail-foreground md:flex">
        {renderRailContent()}
      </aside>

      {mobileNavOpen && (
        <div className="fixed inset-0 z-50 flex md:hidden">
          <div
            className="fixed inset-0 bg-black/55"
            onClick={() => setMobileNavOpen(false)}
            aria-hidden="true"
          />
          <aside className="relative z-10 flex w-64 max-w-[82vw] flex-col bg-rail text-rail-foreground shadow-xl">
            <button
              type="button"
              onClick={() => setMobileNavOpen(false)}
              className="absolute right-3 top-3 rounded p-1 text-white/70 hover:bg-white/10"
              aria-label="Close navigation"
            >
              <X className="h-4 w-4" />
            </button>
            {renderRailContent()}
          </aside>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <ModeBanner
          dataMode={user.data_mode}
          sendMode={user.send_mode}
          goLiveApproved={user.go_live_approved}
        />

        <header className="flex h-13 items-center justify-between border-b border-border bg-card/90 px-4 py-2 backdrop-blur-sm md:px-6">
          <div className="flex items-center gap-3 min-w-0">
            <button
              type="button"
              onClick={() => setMobileNavOpen(true)}
              className="inline-flex rounded-md border border-border p-1.5 hover:bg-surface-subtle md:hidden"
              aria-label="Open navigation"
            >
              <Menu className="h-4 w-4" />
            </button>
            <div className="flex items-center gap-2 text-xs text-muted-foreground truncate">
              <span className="font-semibold text-foreground">
                {activeNav ? tNav(activeNav.key) : tApp("name")}
              </span>
              <span className="hidden sm:inline text-border">/</span>
              <span className="hidden sm:inline font-mono text-[11px]">
                {user.timezone} • {user.currency}
              </span>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => {
                setQuickFilter("");
                setQuickOpen(true);
              }}
              className="hidden sm:inline-flex items-center gap-2 rounded-md border border-border bg-background px-2.5 py-1 text-[11px] font-medium text-muted-foreground hover:bg-surface-subtle hover:text-foreground"
            >
              <Command className="h-3 w-3" />
              <span>Jump</span>
              <kbd className="rounded border border-border bg-card px-1 font-mono text-[10px]">
                Ctrl K
              </kbd>
            </button>
            <button
              type="button"
              onClick={toggleLocale}
              className="khata-btn-outline px-2.5 py-1 text-[11px]"
              aria-label="Toggle language"
            >
              <Globe className="h-3.5 w-3.5" />
              {tCommon("language")}
            </button>
            <button
              type="button"
              onClick={toggleTheme}
              className="khata-btn-outline px-2.5 py-1 text-[11px]"
              aria-label="Toggle theme"
            >
              {theme === "dark" ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
              <span className="hidden sm:inline">
                {theme === "dark" ? tCommon("light") : tCommon("dark")}
              </span>
            </button>
            <button
              type="button"
              onClick={handleLogout}
              className="khata-btn-outline px-2.5 py-1 text-[11px] text-destructive hover:bg-destructive/10"
            >
              <LogOut className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">{tAuth("logout")}</span>
            </button>
          </div>
        </header>

        <main className="mx-auto w-full max-w-[1380px] flex-1 p-4 md:p-7">
          {routeAllowed ? (
            children
          ) : (
            <div className="khata-sheet mx-auto max-w-lg border-l-4 border-l-destructive p-6 space-y-3">
              <div className="text-xs font-semibold uppercase tracking-wide text-destructive">
                Access Restricted
              </div>
              <h1 className="text-lg font-bold tracking-tight text-foreground">
                Role permission required
              </h1>
              <p className="text-xs text-muted-foreground">
                Signed in as <strong className="text-foreground">{ROLE_LABELS[user.role]}</strong>.
                This section is restricted for your role.
              </p>
              <Link href="/" className="khata-btn-primary inline-flex">
                Back to Overview
              </Link>
            </div>
          )}
        </main>
      </div>

      {quickOpen && (
        <div
          className="fixed inset-0 z-50 flex items-start justify-center bg-black/50 pt-20 px-4"
          onClick={() => setQuickOpen(false)}
        >
          <div
            className="w-full max-w-md overflow-hidden rounded-lg border border-border bg-card shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center gap-2 border-b border-border px-3.5 py-2.5">
              <Command className="h-4 w-4 text-muted-foreground" />
              <input
                type="text"
                autoFocus
                value={quickFilter}
                onChange={(e) => setQuickFilter(e.target.value)}
                placeholder="Go to module (invoices, approvals, parties...)"
                className="w-full bg-transparent text-sm outline-none placeholder:text-muted-foreground"
              />
              <button
                type="button"
                onClick={() => setQuickOpen(false)}
                className="text-[11px] text-muted-foreground hover:text-foreground"
              >
                ESC
              </button>
            </div>
            <div className="max-h-72 overflow-y-auto p-1.5">
              {quickResults.map((item) => {
                const Icon = ICON_MAP[item.key] || LayoutDashboard;
                return (
                  <button
                    key={item.key}
                    type="button"
                    onClick={() => {
                      setQuickOpen(false);
                      router.push(item.href);
                    }}
                    className="flex w-full items-center justify-between rounded-md px-3 py-2 text-left text-xs font-medium hover:bg-surface-subtle"
                  >
                    <span className="flex items-center gap-2.5">
                      <Icon className="h-4 w-4 text-primary" />
                      <span>{tNav(item.key)}</span>
                    </span>
                    <span className="font-mono text-[11px] text-muted-foreground">{item.href}</span>
                  </button>
                );
              })}
              {quickResults.length === 0 && (
                <div className="px-3 py-6 text-center text-xs text-muted-foreground">
                  No matching modules.
                </div>
              )}
            </div>
          </div>
        </div>
      )}
      {data?.authenticated && <CopilotDrawer appLocale={locale} />}
    </div>
  );
}
