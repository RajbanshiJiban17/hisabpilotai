"use client";

import React, { useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowUpRight, CheckCircle2, Play, RefreshCw, Sparkles } from "lucide-react";
import { useTranslations } from "next-intl";
import { Bar, BarChart, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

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
import { formatAgingBucket, formatDateTime, formatNpr, formatStatus } from "@/lib/format";
import { getNavItemsForRole, ROLE_LABELS, type NavKey } from "@/lib/rbac";
import {
  NoticeBar,
  PageHeader,
  StatCell,
  StatusPill,
} from "@/components/ui/WorkspacePrimitives";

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

const BUCKET_ORDER = ["current", "due_today", "1_7", "8_15", "16_30", "31_60", "60_plus"];

const BUCKET_TO_INVOICE_FILTER: Record<string, string> = {
  current: "upcoming",
  due_today: "due_today",
  "1_7": "1-7",
  "8_15": "8-15",
  "16_30": "16-30",
  "31_60": "31-60",
  "60_plus": "60+",
};

const DAILY_PIPELINE_STAGES = [
  "import",
  "validate",
  "reconcile",
  "calculate",
  "policy",
  "prepare",
  "approval",
  "queue",
  "send",
  "track",
  "report",
] as const;

const BAR_COLORS: Record<string, string> = {
  current: "#0F5C4D",
  due_today: "#2A7D6B",
  "1_7": "#D49B38",
  "8_15": "#D97736",
  "16_30": "#C25934",
  "31_60": "#A93B2B",
  "60_plus": "#7C2318",
};

export default function OverviewPage() {
  const router = useRouter();
  const qc = useQueryClient();
  const [opsBanner, setOpsBanner] = useState<string | null>(null);
  const [selectedSummaryIdx, setSelectedSummaryIdx] = useState(0);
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
        `Daily summary generated for ${res.summary_date}${
          res.email_sent ? ` (${res.email_recipient_count} owner email(s) queued/recorded)` : ""
        }.`,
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

  const agingChartData = useMemo(() => {
    if (!report) return [];
    const totals = new Map<string, number>();
    for (const row of report.invoice_rows) {
      const val = Number.parseFloat(row.computed_outstanding);
      if (!Number.isFinite(val) || val <= 0) continue;
      totals.set(row.aging_bucket, (totals.get(row.aging_bucket) ?? 0) + val);
    }
    return BUCKET_ORDER.filter((b) => (totals.get(b) ?? 0) > 0).map((b) => ({
      bucket: b,
      label: formatAgingBucket(b),
      amount: Math.round((totals.get(b) ?? 0) * 100) / 100,
    }));
  }, [report]);

  if (!data) return null;

  const recentJobs = jobs.slice(0, 5);
  const roleNavItems: Array<{ key: NavKey; href: string }> = getNavItemsForRole(data.user.role)
    .filter((item) => item.key !== "overview")
    .map((item) => ({ key: item.key, href: item.href }));

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Treasury & Collections Desk"
        title={t("welcome")}
        subtitle={`${data.user.company_name} • ${ROLE_LABELS[data.user.role]}`}
        actions={
          <>
            {canReadImports && freshness && (
              <Link href="/imports">
                <StatusPill
                  label={`${freshness.is_stale ? tImports("stale") : tImports("fresh")} • ${formatDateTime(freshness.last_successful_import_at)}`}
                  tone={freshness.is_stale ? "warning" : "success"}
                />
              </Link>
            )}
            {canGenerateSummary && (
              <button
                type="button"
                onClick={() => genSummaryMut.mutate()}
                disabled={genSummaryMut.isPending}
                className="khata-btn-outline"
              >
                <RefreshCw
                  className={`h-3.5 w-3.5 ${genSummaryMut.isPending ? "animate-spin" : ""}`}
                />
                {genSummaryMut.isPending ? "Generating..." : "Refresh Summary"}
              </button>
            )}
            {canManageOps && (
              <button
                type="button"
                onClick={() => runPipelineMut.mutate()}
                disabled={runPipelineMut.isPending}
                className="khata-btn-primary"
              >
                <Play className="h-3.5 w-3.5" />
                {runPipelineMut.isPending ? "Running Pipeline..." : "Run Daily Pipeline"}
              </button>
            )}
          </>
        }
      />

      {opsBanner && (
        <NoticeBar tone="success" onDismiss={() => setOpsBanner(null)}>
          {opsBanner}
        </NoticeBar>
      )}

      {/* Unified Horizontal Accounting Strip */}
      {report && (
        <section className="khata-strip grid-cols-1 sm:grid-cols-2 lg:grid-cols-4">
          <Link href="/invoices" className="block transition-colors hover:bg-surface-subtle/60">
            <StatCell
              label="Total Receivable (Net)"
              value={formatNpr(report.totals.computed_net_outstanding)}
              subtext={`Across ${report.totals.total_invoices_count.toLocaleString("en-IN")} sales bills`}
              tone="primary"
            />
          </Link>

          <Link href="/payments" className="block transition-colors hover:bg-surface-subtle/60">
            <StatCell
              label="Payments Allocated"
              value={formatNpr(report.totals.total_payments_allocated)}
              subtext={`Unapplied: ${formatNpr(report.totals.total_unapplied_receipts)}`}
              tone="success"
            />
          </Link>

          <Link href="/reports" className="block transition-colors hover:bg-surface-subtle/60">
            <StatCell
              label="Customer Advances"
              value={formatNpr(report.totals.total_advance_receipts)}
              subtext={`${report.party_rows.length} active customer accounts`}
            />
          </Link>

          <Link
            href={canReadExceptions ? "/exceptions" : "/reports"}
            className="block transition-colors hover:bg-surface-subtle/60"
          >
            <StatCell
              label={canReadExceptions ? "Items Needing Review" : tCommon("role")}
              value={canReadExceptions ? openExceptions.length : ROLE_LABELS[data.user.role]}
              subtext={
                canReadExceptions
                  ? "Unmatched receipts, duplicates, or missing contacts"
                  : `${data.user.timezone} • ${data.user.currency}`
              }
              tone={canReadExceptions && openExceptions.length > 0 ? "warning" : "default"}
            />
          </Link>
        </section>
      )}

      {/* 11-Stage Daily Automation Pipeline Stepper */}
      {detailedHealth && (
        <section className="khata-sheet p-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div className="text-[11px] font-semibold uppercase tracking-[0.08em] text-muted-foreground">
              Daily Cycle Pipeline (11 Stages)
            </div>
            {(() => {
              const overall = detailedHealth.recent_jobs.find(
                (j) => j.job_type === "daily_pipeline",
              );
              return overall ? (
                <span className="font-mono text-[11px] text-muted-foreground">
                  Last run: {formatDateTime(overall.last_run_at)}
                  {overall.last_duration_ms !== null ? ` (${overall.last_duration_ms} ms)` : ""}
                </span>
              ) : (
                <span className="text-[11px] text-muted-foreground">Not triggered yet today</span>
              );
            })()}
          </div>
          <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-4 md:grid-cols-6 xl:grid-cols-11">
            {DAILY_PIPELINE_STAGES.map((stage, idx) => {
              const job = detailedHealth.recent_jobs.find(
                (j) => j.job_type === `pipeline_${stage}`,
              );
              const status = job?.run_status ?? "idle";
              const dotClass =
                status === "succeeded"
                  ? "bg-emerald-500"
                  : status === "failed"
                    ? "bg-destructive"
                    : status === "running"
                      ? "bg-amber-500 animate-pulse"
                      : "bg-border";
              return (
                <div
                  key={stage}
                  title={job?.last_error || `${stage}: ${status}`}
                  className="rounded-md border border-border bg-surface-subtle/40 px-2.5 py-2 text-[11px]"
                >
                  <div className="flex items-center justify-between gap-1">
                    <span className="font-mono text-[10px] text-muted-foreground">
                      {String(idx + 1).padStart(2, "0")}
                    </span>
                    <span className={`h-2 w-2 rounded-full ${dotClass}`} />
                  </div>
                  <div className="mt-1 font-semibold capitalize text-foreground">{stage}</div>
                  <div className="font-mono text-[10px] text-muted-foreground">
                    {job?.last_duration_ms !== null && job?.last_duration_ms !== undefined
                      ? `${job.last_duration_ms}ms`
                      : status}
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      )}

      {/* Visual Ageing Breakdown + Telemetry */}
      <section className="grid gap-5 lg:grid-cols-12">
        <div className="khata-sheet p-5 lg:col-span-7">
          <div className="flex items-center justify-between gap-2 border-b border-border pb-3">
            <div>
              <h2 className="text-sm font-bold tracking-tight">Receivables Ageing Composition</h2>
              <p className="text-xs text-muted-foreground">
                Open NPR balance distributed across due and overdue buckets.
              </p>
            </div>
            <Link
              href="/invoices"
              className="inline-flex items-center gap-1 text-xs font-semibold text-primary hover:underline"
            >
              Inspect Bills <ArrowUpRight className="h-3.5 w-3.5" />
            </Link>
          </div>

          {agingChartData.length === 0 ? (
            <div className="flex h-52 items-center justify-center text-xs text-muted-foreground">
              No positive open balances in the current ledger snapshot.
            </div>
          ) : (
            <div className="mt-4 h-56 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart
                  data={agingChartData}
                  margin={{ top: 8, right: 12, left: 0, bottom: 4 }}
                >
                  <XAxis
                    dataKey="label"
                    tick={{ fontSize: 11, fill: "hsl(var(--muted-foreground))" }}
                    axisLine={false}
                    tickLine={false}
                  />
                  <YAxis
                    tick={{ fontSize: 11, fill: "hsl(var(--muted-foreground))" }}
                    axisLine={false}
                    tickLine={false}
                    width={64}
                    tickFormatter={(v: number) =>
                      v >= 100000 ? `${(v / 100000).toFixed(1)}L` : `${Math.round(v / 1000)}k`
                    }
                  />
                  <Tooltip
                    formatter={(val) => [formatNpr(String(val ?? 0)), "Outstanding"]}
                    contentStyle={{
                      backgroundColor: "hsl(var(--card))",
                      borderColor: "hsl(var(--border))",
                      borderRadius: "6px",
                      fontSize: "12px",
                    }}
                  />
                  <Bar
                    dataKey="amount"
                    radius={[4, 4, 0, 0]}
                    maxBarSize={44}
                    className="cursor-pointer"
                    onClick={(entry: { bucket?: string }) => {
                      const mapped = entry?.bucket
                        ? BUCKET_TO_INVOICE_FILTER[entry.bucket]
                        : undefined;
                      router.push(mapped ? `/invoices?aging_bucket=${mapped}` : "/invoices");
                    }}
                  >
                    {agingChartData.map((entry) => (
                      <Cell key={entry.bucket} fill={BAR_COLORS[entry.bucket] ?? "#0F5C4D"} />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </div>

        <div className="khata-sheet p-5 lg:col-span-5">
          <div className="flex items-center justify-between border-b border-border pb-3">
            <div>
              <h2 className="text-sm font-bold tracking-tight">System Health &amp; Sync Pulse</h2>
              <p className="text-xs text-muted-foreground">
                Live API, MySQL, Queue, Channels &amp; Disk checks.
              </p>
            </div>
            {detailedHealth && (
              <StatusPill
                label={detailedHealth.overall_status.toUpperCase()}
                tone={
                  detailedHealth.overall_status === "ok"
                    ? "success"
                    : detailedHealth.overall_status === "degraded"
                      ? "warning"
                      : "danger"
                }
                pulse={detailedHealth.overall_status !== "ok"}
              />
            )}
          </div>

          {detailedHealth?.stale_data_alert && (
            <div className="mt-3">
              <NoticeBar tone="warning">
                Stale-Data Alert: Scheduled BUSY import is missing or overdue; financial reminders
                are paused.
              </NoticeBar>
            </div>
          )}

          <div className="mt-3 divide-y divide-border/70 rounded-md border border-border bg-background/60">
            {(detailedHealth?.components ?? []).map((comp) => (
              <div
                key={comp.name}
                className="flex items-center justify-between px-3 py-1.5 text-xs"
              >
                <span className="font-medium capitalize text-foreground/90">
                  {comp.name.replaceAll("_", " ")}
                </span>
                <StatusPill
                  label={comp.status}
                  tone={
                    comp.status === "ok"
                      ? "success"
                      : comp.status === "warning"
                        ? "warning"
                        : "danger"
                  }
                />
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Owner Brief Memo + Workspace Index */}
      <section className="grid gap-5 lg:grid-cols-12">
        <div className="space-y-5 lg:col-span-7">
          <div className="khata-sheet overflow-hidden border-t-2 border-t-accent-warm p-5">
            {(() => {
              const activeSummary = summaries[selectedSummaryIdx] ?? summaries[0] ?? null;
              return (
                <>
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3">
                    <div className="flex items-center gap-2">
                      <Sparkles className="h-4 w-4 text-accent-warm" />
                      <div>
                        <h2 className="text-sm font-bold tracking-tight">Daily Owner Brief</h2>
                        <p className="text-[11px] text-muted-foreground">
                          Verified brief computed strictly from live DB figures.
                        </p>
                      </div>
                    </div>
                    {activeSummary && !activeSummary.is_read && (
                      <button
                        type="button"
                        onClick={() => markReadMut.mutate(activeSummary.id)}
                        className="khata-btn-outline text-[11px]"
                      >
                        <CheckCircle2 className="h-3.5 w-3.5 text-primary" />
                        Mark Read
                      </button>
                    )}
                  </div>

                  {!activeSummary ? (
                    <p className="py-6 text-xs text-muted-foreground">
                      No daily summary generated yet. Click &quot;Refresh Summary&quot; or &quot;Run
                      Daily Pipeline&quot;.
                    </p>
                  ) : (
                    <div className="mt-3 space-y-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap gap-1.5">
                          {summaries.map((s, idx) => (
                            <button
                              key={s.id}
                              type="button"
                              onClick={() => setSelectedSummaryIdx(idx)}
                              className={`rounded px-2 py-1 font-mono text-[11px] transition-colors ${
                                idx === (summaries[selectedSummaryIdx] ? selectedSummaryIdx : 0)
                                  ? "bg-primary text-primary-foreground font-semibold"
                                  : "border border-border bg-surface-subtle/50 text-muted-foreground hover:text-foreground"
                              }`}
                            >
                              {s.summary_date}
                            </button>
                          ))}
                        </div>
                        {!activeSummary.is_read && <StatusPill label="Unread" tone="primary" />}
                      </div>
                      <pre className="whitespace-pre-wrap rounded-md border border-border bg-surface-subtle/50 p-3.5 font-sans text-xs leading-relaxed text-foreground/85">
                        {activeSummary.narrative_text}
                      </pre>
                    </div>
                  )}
                </>
              );
            })()}
          </div>

          {canReadImports && (
            <div className="khata-sheet overflow-hidden">
              <div className="flex items-center justify-between border-b border-border px-5 py-3.5">
                <div>
                  <h2 className="text-sm font-bold tracking-tight">{t("syncImportSummary")}</h2>
                  <p className="text-[11px] text-muted-foreground">{t("day3Note")}</p>
                </div>
                <Link href="/imports" className="khata-btn-outline">
                  {t("openImports")}
                </Link>
              </div>

              {recentJobs.length === 0 ? (
                <p className="p-5 text-xs text-muted-foreground">{t("noImportsYet")}</p>
              ) : (
                <table className="khata-table">
                  <thead>
                    <tr>
                      <th>Source File</th>
                      <th>Dataset</th>
                      <th className="text-right">Imported</th>
                      <th className="text-right">Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {recentJobs.map((job) => (
                      <tr key={job.id}>
                        <td>
                          <Link
                            href={`/imports?job=${job.id}`}
                            className="font-medium text-primary hover:underline"
                          >
                            {job.source_file}
                          </Link>
                        </td>
                        <td className="capitalize text-muted-foreground">{job.dataset_type}</td>
                        <td className="ledger-nums text-right">
                          <span className="font-medium text-emerald-700 dark:text-emerald-400">
                            {job.accepted_rows.toLocaleString("en-IN")}
                          </span>
                          {job.quarantined_rows > 0 && (
                            <span className="ml-2 text-xs text-accent-warm">
                              ({job.quarantined_rows} flagged)
                            </span>
                          )}
                        </td>
                        <td className="text-right">
                          <StatusPill
                            label={formatStatus(job.status)}
                            tone={job.status === "succeeded" ? "success" : "warning"}
                          />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          )}
        </div>

        <div className="khata-sheet h-fit overflow-hidden lg:col-span-5">
          <div className="border-b border-border px-5 py-3.5">
            <h2 className="text-sm font-bold tracking-tight">{t("roleFeaturesTitle")}</h2>
            <p className="text-[11px] text-muted-foreground">{t("roleFeaturesDesc")}</p>
          </div>
          <div className="divide-y divide-border/75">
            {roleNavItems.map((item) => (
              <Link
                key={item.key}
                href={item.href}
                className="group flex items-center justify-between gap-3 px-5 py-3 transition-colors hover:bg-surface-subtle/60"
              >
                <div className="min-w-0">
                  <div className="text-xs font-semibold text-foreground group-hover:text-primary">
                    {tNav(item.key)}
                  </div>
                  <div className="truncate text-[11px] text-muted-foreground">
                    {t(`featureDesc.${item.key}`)}
                  </div>
                </div>
                <ArrowUpRight className="h-4 w-4 shrink-0 text-muted-foreground transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:text-primary" />
              </Link>
            ))}
          </div>
        </div>
      </section>
    </div>
  );
}
