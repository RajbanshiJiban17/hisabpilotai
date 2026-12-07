"use client";

import React, { useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";

import {
  apiFetch,
  type AuthStatus,
  type DailyPipelineRunRecord,
  type DailySummaryRecord,
  type DetailedHealthRecord,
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

const UPCOMING_MODULES = new Set<NavKey>([]);

export default function OverviewPage() {
  const qc = useQueryClient();
  const [opsBanner, setOpsBanner] = useState<string | null>(null);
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
  const canManageOps = Boolean(data && data.user.role === "owner_admin");
  const canGenerateSummary = Boolean(
    data && ["owner_admin", "accounts_manager"].includes(data.user.role),
  );

  const { data: detailedHealth } = useQuery<DetailedHealthRecord>({
    queryKey: ["health", "detailed"],
    queryFn: () => apiFetch<DetailedHealthRecord>("/health/detailed"),
    enabled: Boolean(data),
  });

  const { data: summaries = [] } = useQuery<DailySummaryRecord[]>({
    queryKey: ["reports", "daily-summaries"],
    queryFn: () => apiFetch<DailySummaryRecord[]>("/reports/daily-summaries?limit=5"),
    enabled: Boolean(data),
  });

  const runPipelineMut = useMutation({
    mutationFn: () => apiFetch<DailyPipelineRunRecord>("/reports/pipeline/run", { method: "POST" }),
    onSuccess: (res) => {
      setOpsBanner(
        `Daily pipeline finished (${res.overall_status}): ${res.stages.length} stage(s) recorded.`,
      );
      void qc.invalidateQueries({ queryKey: ["reports"] });
      void qc.invalidateQueries({ queryKey: ["health"] });
      void qc.invalidateQueries({ queryKey: ["notifications"] });
      void qc.invalidateQueries({ queryKey: ["approvals"] });
    },
  });

  const genSummaryMut = useMutation({
    mutationFn: () =>
      apiFetch<DailySummaryRecord>("/reports/daily-summaries/generate", {
        method: "POST",
        body: JSON.stringify({ send_email: true, use_ai: true }),
      }),
    onSuccess: (res) => {
      setOpsBanner(
        `Daily summary generated for ${res.summary_date}${res.email_sent ? ` (${res.email_recipient_count} owner email(s) queued/recorded)` : ""}.`,
      );
      void qc.invalidateQueries({ queryKey: ["reports", "daily-summaries"] });
    },
  });

  const markReadMut = useMutation({
    mutationFn: (summaryId: number) =>
      apiFetch<DailySummaryRecord>(`/reports/daily-summaries/${summaryId}/read`, {
        method: "POST",
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["reports", "daily-summaries"] });
    },
  });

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

      {opsBanner && (
        <div className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-4 py-2.5 text-xs text-emerald-700 dark:text-emerald-300">
          {opsBanner}
        </div>
      )}

      <section className="grid gap-4 lg:grid-cols-2">
        <div className="rounded-xl border border-border bg-card p-5 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-base font-semibold">Daily Owner Summary</h2>
              <p className="text-xs text-muted-foreground">
                Verified daily brief computed from live invoices, payments, approvals, and reminders.
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              {canGenerateSummary && (
                <button
                  type="button"
                  onClick={() => genSummaryMut.mutate()}
                  disabled={genSummaryMut.isPending}
                  className="rounded-md border border-border px-2.5 py-1 text-xs font-medium hover:bg-muted disabled:opacity-50"
                >
                  {genSummaryMut.isPending ? "Generating..." : "Refresh Summary"}
                </button>
              )}
              {canManageOps && (
                <button
                  type="button"
                  onClick={() => runPipelineMut.mutate()}
                  disabled={runPipelineMut.isPending}
                  className="rounded-md bg-primary px-2.5 py-1 text-xs font-medium text-primary-foreground hover:opacity-90 disabled:opacity-50"
                >
                  {runPipelineMut.isPending ? "Running Pipeline..." : "Run Daily Pipeline"}
                </button>
              )}
            </div>
          </div>

          {summaries.length === 0 ? (
            <p className="text-xs text-muted-foreground">
              No daily summary generated yet. Click &quot;Refresh Summary&quot; or &quot;Run Daily Pipeline&quot;.
            </p>
          ) : (
            <div className="space-y-2 rounded-lg border border-border bg-background p-3 text-xs">
              <div className="flex items-center justify-between">
                <span className="font-semibold">
                  Summary for {summaries[0]?.summary_date}
                  {!summaries[0]?.is_read && (
                    <span className="ml-2 rounded-full bg-primary/15 px-2 py-0.5 text-[10px] text-primary">
                      Unread
                    </span>
                  )}
                </span>
                {summaries[0] && !summaries[0].is_read && (
                  <button
                    type="button"
                    onClick={() => markReadMut.mutate(summaries[0]!.id)}
                    className="text-[11px] font-medium text-primary hover:underline"
                  >
                    Mark Read
                  </button>
                )}
              </div>
              <pre className="whitespace-pre-wrap font-sans text-xs text-muted-foreground leading-relaxed">
                {summaries[0]?.narrative_text}
              </pre>
            </div>
          )}
        </div>

        <div className="rounded-xl border border-border bg-card p-5 space-y-3">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-base font-semibold">System Health &amp; Stale-Data Monitor</h2>
              <p className="text-xs text-muted-foreground">
                Live API, MySQL, Redis, Scheduler, Sync Agent, Messaging Providers, and Disk checks.
              </p>
            </div>
            {detailedHealth && (
              <span
                className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                  detailedHealth.overall_status === "ok"
                    ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
                    : detailedHealth.overall_status === "degraded"
                      ? "bg-amber-500/15 text-amber-700 dark:text-amber-300"
                      : "bg-rose-500/15 text-rose-700 dark:text-rose-300"
                }`}
              >
                {detailedHealth.overall_status.toUpperCase()}
              </span>
            )}
          </div>

          {detailedHealth?.stale_data_alert && (
            <div className="rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs text-amber-700 dark:text-amber-300">
              Stale-Data Alert: Scheduled BUSY import is missing or overdue; financial reminders are safely paused.
            </div>
          )}

          <div className="grid grid-cols-2 gap-2 text-xs">
            {(detailedHealth?.components ?? []).map((comp) => (
              <div
                key={comp.name}
                className="flex items-center justify-between rounded border border-border bg-background px-2.5 py-1.5"
              >
                <span className="font-medium capitalize">{comp.name.replaceAll("_", " ")}</span>
                <span
                  className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                    comp.status === "ok"
                      ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
                      : comp.status === "warning"
                        ? "bg-amber-500/15 text-amber-700 dark:text-amber-300"
                        : "bg-rose-500/15 text-rose-700 dark:text-rose-300"
                  }`}
                >
                  {comp.status}
                </span>
              </div>
            ))}
          </div>
        </div>
      </section>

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
