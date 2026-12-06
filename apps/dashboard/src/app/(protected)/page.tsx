"use client";

import React from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";

import {
  apiFetch,
  type AuthStatus,
  type ExceptionItemRecord,
  type FreshnessStatusRecord,
  type ImportJobRecord,
  type ReconciliationReportRecord,
} from "@/lib/api";
import { formatDateTime, formatNpr, formatStatus } from "@/lib/format";
import { getNavItemsForRole, ROLE_LABELS, type NavKey } from "@/lib/rbac";

const IMPORT_VIEW_ROLES = new Set([
  "owner_admin",
  "accounts_manager",
  "accounts_staff",
]);
const EXCEPTION_VIEW_ROLES = new Set([
  "owner_admin",
  "accounts_manager",
  "accounts_staff",
  "supervisor_approver",
]);

const UPCOMING_MODULES = new Set<NavKey>(["approvals", "notifications"]);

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
  const canReadExceptions = Boolean(data && EXCEPTION_VIEW_ROLES.has(data.user.role));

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

  const { data: report } = useQuery<ReconciliationReportRecord>({
    queryKey: ["reports", "reconciliation", "overview"],
    queryFn: () => apiFetch<ReconciliationReportRecord>("/reports/reconciliation"),
    enabled: Boolean(data),
  });

  const { data: openExceptions = [] } = useQuery<ExceptionItemRecord[]>({
    queryKey: ["exceptions", "open-count"],
    queryFn: () => apiFetch<ExceptionItemRecord[]>("/exceptions?status=open"),
    enabled: canReadExceptions,
  });

  if (!data) return null;

  const recentJobs = jobs.slice(0, 5);
  const roleNavItems = getNavItemsForRole(data.user.role).filter(
    (item) => item.key !== "overview",
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">{t("welcome")}</h1>
          <p className="text-sm text-muted-foreground">
            {data.user.company_name} • {ROLE_LABELS[data.user.role]}
          </p>
        </div>
        {canReadImports && freshness && (
          <Link
            href="/imports"
            className={`inline-flex items-center gap-2 rounded-full border px-3 py-1.5 text-xs font-medium ${
              freshness.is_stale
                ? "border-amber-500/40 bg-amber-500/10 text-amber-600 dark:text-amber-400"
                : "border-emerald-500/40 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
            }`}
          >
            {freshness.is_stale ? tImports("stale") : tImports("fresh")} •{" "}
            {formatDateTime(freshness.last_successful_import_at)}
          </Link>
        )}
      </div>

      {report && (
        <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <Link
            href="/invoices"
            className="rounded-xl border border-border bg-card p-5 transition-colors hover:border-primary/50"
          >
            <div className="text-xs font-medium text-muted-foreground">
              Total Receivable (Net)
            </div>
            <div className="mt-1.5 text-xl font-bold text-primary">
              {formatNpr(report.totals.computed_net_outstanding)}
            </div>
            <div className="mt-1 text-xs text-muted-foreground">
              Across {report.totals.total_invoices_count.toLocaleString("en-IN")} sales bills
            </div>
          </Link>

          <Link
            href="/payments"
            className="rounded-xl border border-border bg-card p-5 transition-colors hover:border-primary/50"
          >
            <div className="text-xs font-medium text-muted-foreground">
              Payments Allocated
            </div>
            <div className="mt-1.5 text-xl font-bold text-emerald-600 dark:text-emerald-400">
              {formatNpr(report.totals.total_payments_allocated)}
            </div>
            <div className="mt-1 text-xs text-muted-foreground">
              Unapplied: {formatNpr(report.totals.total_unapplied_receipts)}
            </div>
          </Link>

          <Link
            href="/reports"
            className="rounded-xl border border-border bg-card p-5 transition-colors hover:border-primary/50"
          >
            <div className="text-xs font-medium text-muted-foreground">
              Customer Advances
            </div>
            <div className="mt-1.5 text-xl font-bold">
              {formatNpr(report.totals.total_advance_receipts)}
            </div>
            <div className="mt-1 text-xs text-muted-foreground">
              {report.party_rows.length} active customer accounts
            </div>
          </Link>

          <Link
            href={canReadExceptions ? "/exceptions" : "/reports"}
            className="rounded-xl border border-border bg-card p-5 transition-colors hover:border-primary/50"
          >
            <div className="text-xs font-medium text-muted-foreground">
              {canReadExceptions ? "Items Needing Review" : tCommon("role")}
            </div>
            <div className="mt-1.5 text-xl font-bold text-amber-600 dark:text-amber-400">
              {canReadExceptions ? openExceptions.length : ROLE_LABELS[data.user.role]}
            </div>
            <div className="mt-1 text-xs text-muted-foreground">
              {canReadExceptions
                ? "Unmatched receipts, similar names, or missing contacts"
                : `${data.user.timezone} • ${data.user.currency}`}
            </div>
          </Link>
        </section>
      )}

      <div className="rounded-xl border border-border bg-card p-6">
        <h2 className="text-base font-semibold">{t("roleFeaturesTitle")}</h2>
        <p className="mt-1 text-sm text-muted-foreground">{t("roleFeaturesDesc")}</p>

        <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {roleNavItems.map((item) => {
            const isUpcoming = UPCOMING_MODULES.has(item.key);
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
                        isUpcoming
                          ? "bg-muted text-muted-foreground"
                          : "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400"
                      }`}
                    >
                      {isUpcoming ? "Soon" : t("statusLive")}
                    </span>
                  </div>
                  <p className="mt-1.5 text-xs text-muted-foreground leading-relaxed">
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

      {canReadImports && (
        <div className="rounded-xl border border-border bg-card p-6">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-base font-semibold">{t("syncImportSummary")}</h2>
              <p className="text-xs text-muted-foreground">{t("day3Note")}</p>
            </div>
            <Link
              href="/imports"
              className="rounded-lg bg-primary px-3.5 py-1.5 text-xs font-medium text-primary-foreground hover:opacity-90"
            >
              {t("openImports")}
            </Link>
          </div>

          {recentJobs.length === 0 ? (
            <p className="mt-4 text-sm text-muted-foreground">{t("noImportsYet")}</p>
          ) : (
            <div className="mt-4 divide-y divide-border rounded-lg border border-border bg-background">
              {recentJobs.map((job) => (
                <Link
                  key={job.id}
                  href={`/imports?job=${job.id}`}
                  className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 text-sm transition-colors hover:bg-muted/40"
                >
                  <div className="flex items-center gap-2.5">
                    <span className="font-medium">{job.source_file}</span>
                    <span className="rounded bg-muted px-2 py-0.5 text-xs capitalize text-muted-foreground">
                      {job.dataset_type}
                    </span>
                  </div>
                  <div className="flex items-center gap-4 text-xs">
                    <span className="text-emerald-600 dark:text-emerald-400 font-medium">
                      {job.accepted_rows.toLocaleString("en-IN")} imported
                    </span>
                    {job.quarantined_rows > 0 && (
                      <span className="text-amber-600 dark:text-amber-400 font-medium">
                        {job.quarantined_rows} flagged
                      </span>
                    )}
                    <span className="rounded-full bg-muted px-2.5 py-0.5 font-medium text-foreground">
                      {formatStatus(job.status)}
                    </span>
                  </div>
                </Link>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
