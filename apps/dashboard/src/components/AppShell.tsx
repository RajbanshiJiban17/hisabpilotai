"use client";

import React, { useEffect } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  CheckSquare,
  FileSpreadsheet,
  FileText,
  Globe,
  History,
  LayoutDashboard,
  LogOut,
  MessageSquare,
  Moon,
  Receipt,
  Settings,
  Shield,
  Sun,
  Users,
  Wallet,
} from "lucide-react";
import { useTranslations } from "next-intl";

import { ApiError, apiFetch, type AuthStatus } from "@/lib/api";
import { getNavItemsForRole, ROLE_LABELS } from "@/lib/rbac";
import { ModeBanner } from "./ModeBanner";
import { useTheme } from "./ThemeProvider";
import { useAppLocale } from "./LocaleProvider";

const ICON_MAP: Record<string, React.ComponentType<{ className?: string }>> = {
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

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const queryClient = useQueryClient();
  const tNav = useTranslations("nav");
  const tAuth = useTranslations("auth");
  const tCommon = useTranslations("common");
  const tApp = useTranslations("app");
  const { theme, toggleTheme } = useTheme();
  const { toggleLocale } = useAppLocale();

  const { data, isLoading, error } = useQuery<AuthStatus, ApiError>({
    queryKey: ["auth", "me"],
    queryFn: () => apiFetch<AuthStatus>("/auth/me"),
    retry: false,
  });

  useEffect(() => {
    if (!isLoading && (error || !data?.authenticated)) {
      router.replace("/login");
    }
  }, [isLoading, error, data, router]);

  if (isLoading || !data?.authenticated) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-background text-sm text-muted-foreground">
        {tCommon("loading")}
      </div>
    );
  }

  const { user } = data;
  const navItems = getNavItemsForRole(user.role);

  const handleLogout = async () => {
    try {
      await apiFetch("/auth/logout", { method: "POST" });
    } finally {
      queryClient.clear();
      router.replace("/login");
    }
  };

  return (
    <div className="flex min-h-screen flex-col bg-background text-foreground">
      <ModeBanner
        dataMode={user.data_mode}
        sendMode={user.send_mode}
        goLiveApproved={user.go_live_approved}
      />
      <div className="flex flex-1">
        <aside className="hidden w-64 shrink-0 flex-col border-r border-border bg-card md:flex">
          <div className="border-b border-border px-5 py-4">
            <div className="text-base font-bold tracking-tight text-primary">{tApp("name")}</div>
            <div className="mt-0.5 text-xs text-muted-foreground truncate">{user.company_name}</div>
          </div>
          <nav className="flex-1 space-y-1 p-3" aria-label="Sidebar Navigation">
            {navItems.map((item) => {
              const Icon = ICON_MAP[item.key] || LayoutDashboard;
              const active = pathname === item.href;
              return (
                <Link
                  key={item.key}
                  href={item.href}
                  className={`flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
                    active
                      ? "bg-primary text-primary-foreground"
                      : "text-foreground/80 hover:bg-muted hover:text-foreground"
                  }`}
                >
                  <Icon className="h-4 w-4 shrink-0" />
                  <span>{tNav(item.key)}</span>
                </Link>
              );
            })}
          </nav>
          <div className="border-t border-border p-4 text-xs">
            <div className="font-semibold truncate">{user.full_name}</div>
            <div className="text-muted-foreground">{ROLE_LABELS[user.role]}</div>
          </div>
        </aside>

        <div className="flex flex-1 flex-col">
          <header className="flex h-14 items-center justify-between border-b border-border bg-card px-4 md:px-6">
            <div className="text-sm font-semibold md:hidden">{tApp("name")}</div>
            <div className="hidden text-xs text-muted-foreground md:block">
              {user.timezone} • {user.currency}
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={toggleLocale}
                className="inline-flex items-center gap-1.5 rounded-md border border-border px-2.5 py-1.5 text-xs font-medium hover:bg-muted"
                aria-label="Toggle language"
              >
                <Globe className="h-3.5 w-3.5" />
                {tCommon("language")}
              </button>
              <button
                type="button"
                onClick={toggleTheme}
                className="inline-flex items-center gap-1.5 rounded-md border border-border px-2.5 py-1.5 text-xs font-medium hover:bg-muted"
                aria-label="Toggle theme"
              >
                {theme === "dark" ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
                {theme === "dark" ? tCommon("light") : tCommon("dark")}
              </button>
              <button
                type="button"
                onClick={handleLogout}
                className="inline-flex items-center gap-1.5 rounded-md border border-border px-2.5 py-1.5 text-xs font-medium text-destructive hover:bg-muted"
              >
                <LogOut className="h-3.5 w-3.5" />
                {tAuth("logout")}
              </button>
            </div>
          </header>
          <main className="flex-1 p-4 md:p-6">{children}</main>
        </div>
      </div>
    </div>
  );
}
