"use client";

import React from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";

import { apiFetch, type AuthStatus } from "@/lib/api";
import { ROLE_LABELS, type NavKey } from "@/lib/rbac";

const IMPORT_VIEW_ROLES = new Set([
  "owner_admin",
  "accounts_manager",
  "accounts_staff",
]);

export function ModulePlaceholder({
  navKey,
  scheduledDay,
}: {
  navKey: NavKey;
  scheduledDay: string;
}) {
  const tNav = useTranslations("nav");
  const tOverview = useTranslations("overview");
  const tPlaceholder = useTranslations("placeholder");
  const { data } = useQuery<AuthStatus>({
    queryKey: ["auth", "me"],
    queryFn: () => apiFetch<AuthStatus>("/auth/me"),
  });

  const canReadImports = Boolean(data && IMPORT_VIEW_ROLES.has(data.user.role));

  return (
    <div className="space-y-4 rounded-xl border border-border bg-card p-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-xl font-bold tracking-tight">{tNav(navKey)}</h1>
        <span className="rounded-full bg-amber-500/15 px-2.5 py-0.5 text-xs font-medium text-amber-500">
          {scheduledDay}
        </span>
      </div>

      <p className="text-sm text-foreground">{tOverview(`featureDesc.${navKey}`)}</p>

      <p className="text-xs text-muted-foreground">
        {tPlaceholder("dataReadyNote")} <span className="font-semibold">{scheduledDay}</span>.
        {data && (
          <>
            {" "}
            ({tPlaceholder("roleAccess")}: <span className="font-semibold">{ROLE_LABELS[data.user.role]}</span>)
          </>
        )}
      </p>

      <div className="flex flex-wrap gap-3 pt-2">
        {canReadImports && (
          <Link
            href="/imports"
            className="rounded-lg bg-primary px-3.5 py-2 text-xs font-medium text-primary-foreground hover:opacity-90"
          >
            {tPlaceholder("viewImports")}
          </Link>
        )}
        <Link
          href="/"
          className="rounded-lg border border-border bg-background px-3.5 py-2 text-xs font-medium hover:bg-muted"
        >
          {tPlaceholder("backOverview")}
        </Link>
      </div>
    </div>
  );
}
