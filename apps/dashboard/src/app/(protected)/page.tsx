"use client";

import React from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";

import {
  apiFetch,
  type AuthStatus,
  type FreshnessStatusRecord,
  type ImportJobRecord,
} from "@/lib/api";
import { getNavItemsForRole, ROLE_LABELS, type NavKey } from "@/lib/rbac";

const IMPORT_VIEW_ROLES = new Set([
  "owner_admin",
  "accounts_manager",
  "accounts_staff",
]);

const MODULE_SCHEDULE: Partial<Record<NavKey, string>> = {
  parties: "Day 3",
  invoices: "Day 3",
  payments: "Day 3",
  exceptions: "Day 4",
  settings: "Day 4",
  approvals: "Day 5",
  notifications: "Day 5",
  reports: "Day 7",
};

export default function OverviewPage() {
  const t = useTranslations("overview");
  const tNav = useTranslations("nav");
  const tCommon = useTranslations("common");
  const tImports = useTranslations("imports");

  const { data } = useQuery<AuthStatus>({
    queryKey: ["auth", "me"],
    queryFn: () => apiFetch<AuthStatus>("/auth/me"),
  });

  const canReadImports = Boolean(data && IMPORT_VIEW_ROLES.has(data.user.role));

  const { data: freshness } = useQuery<FreshnessStatusRecord>({
    queryKey: ["imports", "freshness"],
    queryFn: () => apiFetch<FreshnessStatusRecord>("/imports/freshness"),
    enabled: canReadImports,
  });

  const { data: jobs = [] } = useQuery<ImportJobRecord[]>({
    queryKey: ["imports", "jobs"],
    queryFn: () => apiFetch<ImportJobRecord[]>("/imports"),
    enabled: canReadImports,
  });

  if (!data) return null;

  const totalAccepted = jobs.reduce((sum, job) => sum + job.accepted_rows, 0);
  const totalQuarantined = jobs.reduce((sum, job) => sum + job.quarantined_rows, 0);
  const recentJobs = jobs.slice(0, 5);
  const roleNavItems = getNavItemsForRole(data.user.role).filter(
    (item) => item.key !== "overview",
  );

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">{t("welcome")}</h1>
        <p className="text-sm text-muted-foreground">{data.user.company_name}</p>
      </div>

      <div className="rounded-xl border border-border bg-card p-6">
        <h2 className="text-base font-semibold">{t("foundationReady")}</h2>
        <p className="mt-1 text-sm text-muted-foreground">{t("foundationDesc")}</p>

        <div className="mt-6 grid gap-4 sm:grid-cols-3">
          <div className="rounded-lg border border-border bg-background p-4">
            <div className="text-xs text-muted-foreground">{tCommon("role")}</div>
            <div className="mt-1 font-semibold">{ROLE_LABELS[data.user.role]}</div>
          </div>
          <div className="rounded-lg border border-border bg-background p-4">
            <div className="text-xs text-muted-foreground">{t("timezone")}</div>
            <div className="mt-1 font-semibold">{data.user.timezone}</div>
          </div>
          <div className="rounded-lg border border-border bg-background p-4">
            <div className="text-xs text-muted-foreground">{t("currency")}</div>
            <div className="mt-1 font-semibold">{data.user.currency}</div>
          </div>
        </div>
      </div>

      <div className="rounded-xl border border-border bg-card p-6">
        <h2 className="text-base font-semibold">{t("roleFeaturesTitle")}</h2>
        <p className="mt-1 text-sm text-muted-foreground">{t("roleFeaturesDesc")}</p>

        <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {roleNavItems.map((item) => {
            const scheduled = MODULE_SCHEDULE[item.key];
            return (
              <Link
                key={item.key}
                href={item.href}
                className="flex flex-col justify-between rounded-lg border border-border bg-background p-4 transition-colors hover:border-primary/60 hover:bg-muted/40"
              >
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-sm">{tNav(item.key)}</span>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
                        scheduled
                          ? "bg-amber-500/15 text-amber-500"
                          : "bg-emerald-500/15 text-emerald-500"
                      }`}
                    >
                      {scheduled ?? t("statusLive")}
                    </span>
                  </div>
                  <p className="mt-1.5 text-xs text-muted-foreground">
                    {t(`featureDesc.${item.key}`)}
                  </p>
                </div>
                <div className="mt-3 text-xs font-medium text-primary">
                  {t("openModule")} →
                </div>
              </Link>
            );
          })}
        </div>
      </div>

      <div className="rounded-xl border border-border bg-card p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <h2 className="text-base font-semibold">{t("syncImportSummary")}</h2>
            {canReadImports && freshness && (
              <span
                className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${
                  freshness.is_stale
                    ? "bg-amber-500/15 text-amber-500"
                    : "bg-emerald-500/15 text-emerald-500"
                }`}
              >
                {freshness.is_stale ? tImports("stale") : tImports("fresh")}
              </span>
            )}
          </div>
          {canReadImports && (
            <Link
              href="/imports"
              className="rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:opacity-90"
            >
              {t("openImports")}
            </Link>
          )}
        </div>

        {!canReadImports ? (
          <p className="mt-3 text-sm text-muted-foreground">{t("importsRestricted")}</p>
        ) : (
          <>
            <div className="mt-4 grid gap-4 sm:grid-cols-4">
              <div className="rounded-lg border border-border bg-background p-4">
                <div className="text-xs text-muted-foreground">{t("importJobs")}</div>
                <div className="mt-1 text-xl font-semibold">{jobs.length}</div>
              </div>
              <div className="rounded-lg border border-border bg-background p-4">
                <div className="text-xs text-muted-foreground">{t("acceptedRows")}</div>
                <div className="mt-1 text-xl font-semibold text-emerald-500">
                  {totalAccepted}
                </div>
              </div>
              <div className="rounded-lg border border-border bg-background p-4">
                <div className="text-xs text-muted-foreground">{t("quarantinedRows")}</div>
                <div className="mt-1 text-xl font-semibold text-amber-500">
                  {totalQuarantined}
                </div>
              </div>
              <div className="rounded-lg border border-border bg-background p-4">
                <div className="text-xs text-muted-foreground">{t("lastSync")}</div>
                <div className="mt-1 text-xs font-medium">
                  {freshness?.last_successful_import_at
                    ? new Date(freshness.last_successful_import_at).toLocaleString()
                    : t("noSyncYet")}
                </div>
              </div>
            </div>

            <div className="mt-5">
              <div className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                {t("recentImports")}
              </div>
              {recentJobs.length === 0 ? (
                <p className="mt-2 text-sm text-muted-foreground">{t("noImportsYet")}</p>
              ) : (
                <div className="mt-2 divide-y divide-border rounded-lg border border-border bg-background">
                  {recentJobs.map((job) => (
                    <Link
                      key={job.id}
                      href={`/imports?job=${job.id}`}
                      className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-sm transition-colors hover:bg-muted/40"
                    >
                      <div className="flex items-center gap-2">
                        <span className="font-mono text-xs text-muted-foreground">
                          #{job.id}
                        </span>
                        <span className="font-medium">{job.source_file}</span>
                        <span className="rounded bg-muted px-1.5 py-0.5 text-xs text-muted-foreground">
                          {job.dataset_type}
                        </span>
                      </div>
                      <div className="flex items-center gap-4 text-xs text-muted-foreground">
                        <span>+{job.accepted_rows} accepted</span>
                        {job.quarantined_rows > 0 && (
                          <span className="text-amber-500">
                            {job.quarantined_rows} quarantined
                          </span>
                        )}
                        <span className="font-medium text-foreground">{job.status}</span>
                      </div>
                    </Link>
                  ))}
                </div>
              )}
            </div>

            <p className="mt-4 text-xs text-muted-foreground">{t("day3Note")}</p>
          </>
        )}
      </div>
    </div>
  );
}
