"use client";

import React, { useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  AlertTriangle,
  ArrowUpRight,
  CalendarClock,
  Check,
  CheckCircle2,
  Copy,
  Play,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Wallet,
} from "lucide-react";
import { useTranslations } from "next-intl";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import {
  ApiError,
  apiFetch,
  type AuthStatus,
  type DailyPipelineRunRecord,
  type DailySummaryRecord,
  type DetailedHealthRecord,
  type OwnerDashboardRecord,
} from "@/lib/api";
import { formatDateTime, formatNpr, formatShortDate, formatStatus } from "@/lib/format";
import { getNavItemsForRole, ROLE_LABELS, type NavKey } from "@/lib/rbac";
import {
  DashboardSkeleton,
  ErrorState,
  NoticeBar,
  PageHeader,
  StatCell,
  StatusPill,
} from "@/components/ui/WorkspacePrimitives";

const BAR_COLORS: Record<string, string> = {
  upcoming: "#0F5C4D",
  due_today: "#2A7D6B",
  "1-7": "#D49B38",
  "8-15": "#D97736",
  "16-30": "#C25934",
  "31-60": "#A93B2B",
  "60+": "#7C2318",
  due_date_missing: "#6B7280",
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

export default function OverviewPage() {
  const router = useRouter();
  const qc = useQueryClient();
  const [opsBanner, setOpsBanner] = useState<string | null>(null);
  const [selectedSummaryIdx, setSelectedSummaryIdx] = useState(0);
  const [upcomingDays, setUpcomingDays] = useState<number>(7);
  const [copiedBrief, setCopiedBrief] = useState(false);
  const t = useTranslations("overview");
  const tNav = useTranslations("nav");
  const tImports = useTranslations("imports");

  const { data } = useQuery<AuthStatus>({
    queryKey: ["auth", "me"],
    queryFn: () => apiFetch<AuthStatus>("/auth/me"),
  });

  const canManageOps = Boolean(data && data.user.role === "owner_admin");
  const canGenerateSummary = Boolean(
    data && ["owner_admin", "accounts_manager"].includes(data.user.role),
  );

  const dashboardQuery = useQuery<OwnerDashboardRecord, ApiError>({
    queryKey: ["reports", "owner-dashboard", upcomingDays],
    queryFn: () =>
      apiFetch<OwnerDashboardRecord>(`/reports/owner-dashboard?upcoming_days=${upcomingDays}`),
    enabled: Boolean(data),
  });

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
        `Daily summary generated for ${res.summary_date}${res.email_sent ? ` (${res.email_recipient_count} owner email(s) queued/recorded)` : ""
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

  const agingChartData = useMemo(() => {
    const buckets = dashboardQuery.data?.aging_buckets ?? [];
    return buckets
      .filter((b) => Number.parseFloat(b.amount_npr) > 0 || b.count > 0)
      .map((b) => ({
        bucket: b.bucket,
        label: b.label.replace(" Days Overdue", "d").replace("Due Date Missing", "Missing Due"),
        count: b.count,
        amount: Math.round(Number.parseFloat(b.amount_npr) * 100) / 100,
      }));
  }, [dashboardQuery.data]);

  const trendChartData = useMemo(() => {
    return (dashboardQuery.data?.daily_trends ?? []).map((pt) => ({
      dateLabel: pt.trend_date.slice(5),
      collections: Math.round(Number.parseFloat(pt.collections_npr) * 100) / 100,
      remindersSent: pt.reminders_sent,
      remindersDelivered: pt.reminders_delivered,
    }));
  }, [dashboardQuery.data]);

  const total14dCollections = useMemo(() => {
    return trendChartData.reduce((acc, pt) => acc + pt.collections, 0);
  }, [trendChartData]);

  if (!data) return null;

  const dash = dashboardQuery.data;
  const roleNavItems: Array<{ key: NavKey; href: string }> = getNavItemsForRole(data.user.role)
    .filter((item) => item.key !== "overview")
    .map((item) => ({ key: item.key, href: item.href }));

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Owner Treasury & Collections Desk"
        title={t("welcome")}
        subtitle={`${data.user.company_name} • ${ROLE_LABELS[data.user.role]}${dash ? ` • Data as of ${formatShortDate(dash.kpis.as_of_date)}` : ""
          }`}
        actions={
          <>
            <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <span>Upcoming</span>
              <select
                aria-label="Upcoming due window"
                value={upcomingDays}
                onChange={(e) => setUpcomingDays(Number(e.target.value))}
                className="khata-input py-1 text-xs"
              >
                <option value={7}>Next 7 days</option>
                <option value={14}>Next 14 days</option>
                <option value={30}>Next 30 days</option>
              </select>
            </label>
            {dash && (
              <Link href="/imports">
                <StatusPill
                  label={`${dash.sync_health.is_data_stale ? tImports("stale") : tImports("fresh")} • ${formatDateTime(dash.sync_health.last_successful_import_at)}`}
                  tone={dash.sync_health.is_data_stale ? "warning" : "success"}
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

      {dashboardQuery.isLoading ? (
        <DashboardSkeleton />
      ) : dashboardQuery.error || !dash ? (
        <ErrorState
          message={dashboardQuery.error?.message || "Failed to load owner dashboard."}
          onRetry={() => void dashboardQuery.refetch()}
        />
      ) : (
        <>
          {dash.sync_health.is_data_stale && (
            <NoticeBar tone="warning">
              Stale-Data Alert ({dash.sync_health.freshness_reason}): Last sync{" "}
              {formatDateTime(dash.sync_health.last_successful_import_at)} • Next scheduled sync{" "}
              {formatDateTime(dash.sync_health.next_scheduled_sync_at)}.
            </NoticeBar>
          )}

          {/* PDF 11.1 Primary KPI Strip */}
          <section className="khata-strip grid-cols-1 sm:grid-cols-2 lg:grid-cols-4">
            <Link href="/invoices" className="block">
              <StatCell
                label="Total Outstanding"
                value={formatNpr(dash.kpis.total_outstanding_npr)}
                subtext={`${dash.kpis.open_invoices_count.toLocaleString("en-IN")} open sales invoice(s) • Explore`}
                icon={<Wallet className="h-4 w-4" />}
                interactive
                tone="primary"
              />
            </Link>

            <Link href="/invoices?aging_bucket=due_today" className="block">
              <StatCell
                label={`Due Today / Next ${dash.kpis.upcoming_days}d`}
                value={formatNpr(dash.kpis.due_today_npr)}
                subtext={`Today (${dash.kpis.due_today_count}) • Next ${dash.kpis.upcoming_days}d: ${formatNpr(dash.kpis.upcoming_due_npr)} (${dash.kpis.upcoming_due_count})`}
                icon={<CalendarClock className="h-4 w-4" />}
                interactive
                tone="success"
              />
            </Link>

            <Link href="/invoices?aging_bucket=60%2B" className="block">
              <StatCell
                label="Overdue Total"
                value={formatNpr(dash.kpis.overdue_npr)}
                subtext={`${dash.kpis.overdue_count.toLocaleString("en-IN")} overdue bill(s) • Missing due: ${dash.kpis.due_date_missing_count}`}
                icon={<AlertTriangle className="h-4 w-4" />}
                interactive
                tone={dash.kpis.overdue_count > 0 ? "danger" : "default"}
              />
            </Link>

            <Link href="/approvals" className="block">
              <StatCell
                label="Control & Attention"
                value={`${dash.kpis.pending_approvals_count} Approvals · ${dash.kpis.open_exceptions_count} Exc`}
                subtext={`Failed imports: ${dash.kpis.failed_imports_count} • Allocated: ${formatNpr(dash.kpis.total_payments_allocated_npr)}`}
                icon={<ShieldCheck className="h-4 w-4" />}
                interactive
                tone={
                  dash.kpis.pending_approvals_count > 0 || dash.kpis.open_exceptions_count > 0
                    ? "warning"
                    : "default"
                }
              />
            </Link>
          </section>

          {/* 11-Stage Daily Automation Pipeline Stepper */}
          {detailedHealth && (() => {
            const succeededStages = DAILY_PIPELINE_STAGES.filter((st) => {
              const j = detailedHealth.recent_jobs.find((r) => r.job_type === `pipeline_${st}`);
              return j?.run_status === "succeeded";
            }).length;
            return (
              <section className="khata-sheet p-4">
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2.5">
                    <div className="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.08em] text-muted-foreground">
                      <CalendarClock className="h-3.5 w-3.5 text-primary" />
                      <span>Daily Cycle Pipeline</span>
                    </div>
                    <StatusPill
                      label={`${succeededStages} / ${DAILY_PIPELINE_STAGES.length} Succeeded`}
                      tone={succeededStages === DAILY_PIPELINE_STAGES.length ? "success" : "neutral"}
                    />
                  </div>
                  <span className="font-mono text-[11px] text-muted-foreground">
                    Last Sync: {formatDateTime(dash.sync_health.last_successful_import_at)} • Next
                    Sync: {formatDateTime(dash.sync_health.next_scheduled_sync_at)}
                  </span>
                </div>
                <div className="mb-3 h-1.5 w-full overflow-hidden rounded-full bg-surface-subtle">
                  <div
                    className="h-full rounded-full bg-emerald-600 transition-all"
                    style={{
                      width: `${Math.round((succeededStages / DAILY_PIPELINE_STAGES.length) * 100)}%`,
                    }}
                  />
                </div>
                <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-4 md:grid-cols-6 xl:grid-cols-11">
                  {DAILY_PIPELINE_STAGES.map((stage, idx) => {
                    const job = detailedHealth.recent_jobs.find(
                      (j) => j.job_type === `pipeline_${stage}`,
                    );
                    const status = job?.run_status ?? "idle";
                    const topBorder =
                      status === "succeeded"
                        ? "border-t-2 border-t-emerald-500 bg-emerald-500/[0.04]"
                        : status === "failed"
                          ? "border-t-2 border-t-destructive bg-destructive/[0.05]"
                          : status === "running"
                            ? "border-t-2 border-t-amber-500 bg-amber-500/[0.06]"
                            : "";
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
                        className={`rounded-md border border-border px-2.5 py-2 text-[11px] transition-colors ${topBorder}`}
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
            );
          })()}

          {/* Ageing Chart + Top Debtors */}
          <section className="grid gap-5 lg:grid-cols-12">
            <div className="khata-sheet flex flex-col justify-between p-5 lg:col-span-6">
              <div>
                <div className="flex items-center justify-between gap-2 border-b border-border pb-3">
                  <div>
                    <h2 className="text-sm font-bold tracking-tight">Overdue Ageing Distribution</h2>
                    <p className="text-xs text-muted-foreground">
                      Click any bar or bucket chip below to filter bills in Invoice Explorer.
                    </p>
                  </div>
                  <Link
                    href="/invoices"
                    className="inline-flex items-center gap-1 text-xs font-semibold text-primary hover:underline"
                  >
                    All Invoices <ArrowUpRight className="h-3.5 w-3.5" />
                  </Link>
                </div>

                {agingChartData.length === 0 ? (
                  <div className="flex h-56 items-center justify-center text-xs text-muted-foreground">
                    No open balances in the current ledger snapshot.
                  </div>
                ) : (
                  <div className="mt-4 h-60 w-full">
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart
                        data={agingChartData}
                        margin={{ top: 8, right: 12, left: 0, bottom: 4 }}
                      >
                        <CartesianGrid
                          strokeDasharray="3 3"
                          vertical={false}
                          stroke="hsl(var(--border))"
                        />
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
                          formatter={(val, _name, item) => [
                            `${formatNpr(String(val ?? 0))} (${item?.payload?.count ?? 0} bills)`,
                            "Outstanding",
                          ]}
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
                          maxBarSize={42}
                          className="cursor-pointer"
                          onClick={(entry: { bucket?: string }) => {
                            if (entry?.bucket) {
                              router.push(
                                `/invoices?aging_bucket=${encodeURIComponent(entry.bucket)}`,
                              );
                            }
                          }}
                        >
                          {agingChartData.map((entry) => (
                            <Cell
                              key={entry.bucket}
                              fill={BAR_COLORS[entry.bucket] ?? "#0F5C4D"}
                            />
                          ))}
                        </Bar>
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                )}
              </div>

              {agingChartData.length > 0 && (
                <div className="mt-3 flex flex-wrap gap-1.5 border-t border-border/75 pt-3">
                  {agingChartData.map((entry) => (
                    <Link
                      key={entry.bucket}
                      href={`/invoices?aging_bucket=${encodeURIComponent(entry.bucket)}`}
                      className="inline-flex items-center gap-1.5 rounded-full border border-border bg-surface-subtle/50 px-2.5 py-1 text-[11px] font-medium text-foreground transition-colors hover:border-primary/40 hover:bg-primary/5"
                    >
                      <span
                        className="h-2 w-2 rounded-full"
                        style={{ backgroundColor: BAR_COLORS[entry.bucket] ?? "#0F5C4D" }}
                      />
                      <span>{entry.label}</span>
                      <span className="ledger-nums font-mono text-muted-foreground">
                        ({entry.count})
                      </span>
                    </Link>
                  ))}
                </div>
              )}
            </div>

            <div className="khata-sheet overflow-hidden lg:col-span-6">
              <div className="flex items-center justify-between border-b border-border px-5 py-3.5">
                <div>
                  <h2 className="text-sm font-bold tracking-tight">Highest Outstanding Parties</h2>
                  <p className="text-xs text-muted-foreground">
                    Ranked by open NPR exposure. Select any party to open its 360° dossier.
                  </p>
                </div>
                <Link
                  href="/parties"
                  className="inline-flex items-center gap-1 text-xs font-semibold text-primary hover:underline"
                >
                  All Parties <ArrowUpRight className="h-3.5 w-3.5" />
                </Link>
              </div>
              {dash.top_debtors.length === 0 ? (
                <p className="p-6 text-center text-xs text-muted-foreground">
                  No open customer balances recorded.
                </p>
              ) : (() => {
                const maxDebtorAmt = Math.max(
                  1,
                  ...dash.top_debtors.map((item) => Number.parseFloat(item.outstanding_npr) || 0),
                );
                return (
                  <table className="khata-table">
                    <thead>
                      <tr>
                        <th>Customer</th>
                        <th className="text-right">Bills</th>
                        <th className="text-right">Overdue</th>
                        <th className="text-right">Outstanding</th>
                      </tr>
                    </thead>
                    <tbody>
                      {dash.top_debtors.map((d, idx) => {
                        const outNum = Number.parseFloat(d.outstanding_npr) || 0;
                        const sharePct = Math.max(6, Math.round((outNum / maxDebtorAmt) * 100));
                        return (
                          <tr
                            key={d.party_id}
                            tabIndex={0}
                            onKeyDown={(e) => {
                              if (e.key === "Enter" || e.key === " ") {
                                e.preventDefault();
                                router.push(`/parties?party_id=${d.party_id}`);
                              }
                            }}
                            onClick={() => router.push(`/parties?party_id=${d.party_id}`)}
                            className="cursor-pointer"
                          >
                            <td>
                              <div className="flex items-center gap-2">
                                <span className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded bg-surface-subtle font-mono text-[10px] font-bold text-muted-foreground">
                                  {idx + 1}
                                </span>
                                <Link
                                  href={`/parties?party_id=${d.party_id}`}
                                  onClick={(e) => e.stopPropagation()}
                                  className="font-semibold text-foreground hover:text-primary hover:underline"
                                >
                                  {d.display_name}
                                </Link>
                                {d.dnc_active && <StatusPill label="DNC" tone="danger" />}
                              </div>
                              <div className="mt-1 flex items-center gap-2 pl-7">
                                <span className="font-mono text-[11px] text-muted-foreground">
                                  {d.busy_party_code}
                                </span>
                                <span className="h-1 flex-1 max-w-[110px] overflow-hidden rounded-full bg-surface-subtle">
                                  <span
                                    className="block h-full rounded-full bg-primary/70"
                                    style={{ width: `${sharePct}%` }}
                                  />
                                </span>
                              </div>
                            </td>
                            <td className="ledger-nums text-right font-mono text-xs">
                              {d.open_invoice_count}
                            </td>
                            <td className="ledger-nums text-right font-mono text-xs text-accent-warm dark:text-amber-400">
                              {formatNpr(d.overdue_npr, false)}
                            </td>
                            <td className="ledger-nums text-right font-mono font-bold text-primary">
                              {formatNpr(d.outstanding_npr)}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                );
              })()}
            </div>
          </section>

          {/* Reminder Funnel + 14-Day Trend + Infrastructure Health */}
          <section className="grid gap-5 lg:grid-cols-12">
            <div className="khata-sheet p-5 lg:col-span-4 space-y-3">
              <div className="flex items-center justify-between border-b border-border pb-3">
                <div>
                  <h2 className="text-sm font-bold tracking-tight">Reminder Status Funnel</h2>
                  <p className="text-xs text-muted-foreground">
                    Live queue, approval, delivery &amp; suppression counts.
                  </p>
                </div>
                <Link
                  href="/notifications"
                  className="inline-flex items-center gap-1 text-xs font-semibold text-primary hover:underline"
                >
                  Queue <ArrowUpRight className="h-3.5 w-3.5" />
                </Link>
              </div>
              {(() => {
                const f = dash.reminder_funnel;
                const rows = [
                  {
                    label: "Queued / Ready",
                    href: "/notifications?status=queued",
                    count: f.queued + f.approved,
                    color: "bg-primary",
                  },
                  {
                    label: "Awaiting Approval",
                    href: "/approvals",
                    count: f.awaiting_approval,
                    color: "bg-amber-500",
                  },
                  {
                    label: "Sent to Provider",
                    href: "/notifications?status=sent",
                    count: f.sent,
                    color: "bg-sky-600",
                  },
                  {
                    label: "Delivered Confirmed",
                    href: "/notifications?status=delivered",
                    count: f.delivered,
                    color: "bg-emerald-600",
                  },
                  {
                    label: "Blocked (Policy/DNC)",
                    href: "/notifications?status=blocked",
                    count: f.blocked,
                    color: "bg-orange-600",
                  },
                  {
                    label: "Failed / Dead Letter",
                    href: "/notifications?status=failed",
                    count: f.failed + f.dead_letter,
                    color: "bg-destructive",
                  },
                ];
                const totalFunnel = rows.reduce((acc, r) => acc + r.count, 0);
                const maxVal = Math.max(1, ...rows.map((r) => r.count));
                return (
                  <div className="space-y-2 pt-1">
                    {rows.map((row) => {
                      const pct = totalFunnel > 0 ? Math.round((row.count / totalFunnel) * 100) : 0;
                      return (
                        <Link
                          key={row.label}
                          href={row.href}
                          className="block rounded-md p-1.5 -mx-1.5 transition-colors hover:bg-surface-subtle/60"
                        >
                          <div className="flex items-center justify-between text-xs">
                            <span className="font-medium text-foreground/90">{row.label}</span>
                            <span className="ledger-nums font-mono font-bold">
                              {row.count.toLocaleString("en-IN")}{" "}
                              <span className="text-[10px] font-normal text-muted-foreground">
                                ({pct}%)
                              </span>
                            </span>
                          </div>
                          <div className="mt-1 h-2 w-full overflow-hidden rounded-full bg-surface-subtle">
                            <div
                              className={`h-full rounded-full transition-all ${row.color}`}
                              style={{ width: `${Math.round((row.count / maxVal) * 100)}%` }}
                            />
                          </div>
                        </Link>
                      );
                    })}
                  </div>
                );
              })()}
            </div>

            <div className="khata-sheet p-5 lg:col-span-5">
              <div className="flex items-center justify-between border-b border-border pb-3">
                <div>
                  <h2 className="text-sm font-bold tracking-tight">14-Day Collections Trend</h2>
                  <p className="text-xs text-muted-foreground">
                    14d Total:{" "}
                    <span className="ledger-nums font-mono font-semibold text-foreground">
                      {formatNpr(total14dCollections.toFixed(2))}
                    </span>{" "}
                    collected across imported receipts.
                  </p>
                </div>
                <Link
                  href="/payments"
                  className="inline-flex items-center gap-1 text-xs font-semibold text-primary hover:underline"
                >
                  Payments <ArrowUpRight className="h-3.5 w-3.5" />
                </Link>
              </div>
              <div className="mt-4 h-56 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart data={trendChartData} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                    <defs>
                      <linearGradient id="collectionsGrad" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="5%" stopColor="#0F5C4D" stopOpacity={0.26} />
                        <stop offset="95%" stopColor="#0F5C4D" stopOpacity={0.02} />
                      </linearGradient>
                    </defs>
                    <CartesianGrid
                      strokeDasharray="3 3"
                      vertical={false}
                      stroke="hsl(var(--border))"
                    />
                    <XAxis
                      dataKey="dateLabel"
                      tick={{ fontSize: 10, fill: "hsl(var(--muted-foreground))" }}
                      axisLine={false}
                      tickLine={false}
                    />
                    <YAxis
                      tick={{ fontSize: 10, fill: "hsl(var(--muted-foreground))" }}
                      axisLine={false}
                      tickLine={false}
                      width={52}
                      tickFormatter={(v: number) =>
                        v >= 100000 ? `${(v / 100000).toFixed(1)}L` : `${Math.round(v / 1000)}k`
                      }
                    />
                    <Tooltip
                      formatter={(val, name) =>
                        name === "collections"
                          ? [formatNpr(String(val ?? 0)), "Receipts"]
                          : [String(val ?? 0), "Reminders Sent"]
                      }
                      contentStyle={{
                        backgroundColor: "hsl(var(--card))",
                        borderColor: "hsl(var(--border))",
                        borderRadius: "6px",
                        fontSize: "12px",
                      }}
                    />
                    <Area
                      type="monotone"
                      dataKey="collections"
                      stroke="#0F5C4D"
                      fill="url(#collectionsGrad)"
                      strokeWidth={2}
                    />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="khata-sheet p-5 lg:col-span-3">
              <div className="flex items-center justify-between border-b border-border pb-3">
                <div>
                  <h2 className="text-sm font-bold tracking-tight">Infra Health</h2>
                  <p className="text-[11px] text-muted-foreground">API, DB, Queue &amp; Disk</p>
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
              <div className="mt-3 divide-y divide-border/70 rounded-md border border-border bg-background/60">
                {(detailedHealth?.components ?? []).map((comp) => (
                  <div
                    key={comp.name}
                    className="flex items-center justify-between px-3 py-2 text-xs"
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

          {/* Daily Owner Brief + Activity Timeline + Quick Shortcuts */}
          <section className="grid gap-5 lg:grid-cols-12">
            <div className="khata-sheet overflow-hidden border-t-2 border-t-accent-warm p-5 lg:col-span-5">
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
                            Computed strictly from live DB figures.
                          </p>
                        </div>
                      </div>
                      <div className="flex items-center gap-1.5">
                        {activeSummary && (
                          <button
                            type="button"
                            onClick={() => {
                              void navigator.clipboard?.writeText(activeSummary.narrative_text);
                              setCopiedBrief(true);
                              setTimeout(() => setCopiedBrief(false), 1800);
                            }}
                            className="khata-btn-outline text-[11px]"
                          >
                            {copiedBrief ? (
                              <Check className="h-3.5 w-3.5 text-emerald-600" />
                            ) : (
                              <Copy className="h-3.5 w-3.5" />
                            )}
                            {copiedBrief ? "Copied" : "Copy"}
                          </button>
                        )}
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
                    </div>

                    {!activeSummary ? (
                      <p className="py-6 text-xs text-muted-foreground">
                        No daily summary generated yet. Click &quot;Refresh Summary&quot; or
                        &quot;Run Daily Pipeline&quot;.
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
                                className={`rounded px-2.5 py-1 font-mono text-[11px] transition-colors ${
                                  idx === (summaries[selectedSummaryIdx] ? selectedSummaryIdx : 0)
                                    ? "bg-primary font-semibold text-primary-foreground"
                                    : "border border-border bg-surface-subtle/50 text-muted-foreground hover:text-foreground"
                                }`}
                              >
                                {s.summary_date}
                              </button>
                            ))}
                          </div>
                          {!activeSummary.is_read && <StatusPill label="Unread" tone="primary" />}
                        </div>
                        <pre className="khata-scroll max-h-64 overflow-y-auto whitespace-pre-wrap rounded-md border border-border bg-surface-subtle/50 p-3.5 font-sans text-xs leading-relaxed text-foreground/90">
                          {activeSummary.narrative_text}
                        </pre>
                      </div>
                    )}
                  </>
                );
              })()}
            </div>

            <div className="khata-sheet overflow-hidden lg:col-span-4">
              <div className="flex items-center justify-between border-b border-border px-5 py-3.5">
                <div className="flex items-center gap-2">
                  <Activity className="h-4 w-4 text-primary" />
                  <h2 className="text-sm font-bold tracking-tight">Activity Timeline</h2>
                </div>
                <Link
                  href="/audit"
                  className="inline-flex items-center gap-1 text-xs font-semibold text-primary hover:underline"
                >
                  Audit Log <ArrowUpRight className="h-3.5 w-3.5" />
                </Link>
              </div>
              {dash.activity_timeline.length === 0 ? (
                <p className="p-5 text-xs text-muted-foreground">No operational events yet.</p>
              ) : (
                <div className="khata-scroll relative max-h-80 space-y-0 overflow-y-auto px-4 py-3">
                  {dash.activity_timeline.map((ev, idx) => (
                    <div key={ev.id} className="relative flex gap-3 pb-3.5 last:pb-0">
                      <div className="flex flex-col items-center">
                        <span className="mt-1 h-2 w-2 shrink-0 rounded-full bg-primary/80" />
                        {idx < dash.activity_timeline.length - 1 && (
                          <span className="mt-1 h-full w-px bg-border" />
                        )}
                      </div>
                      <div className="min-w-0 flex-1 text-xs">
                        <div className="flex items-center justify-between gap-2">
                          <span className="truncate font-semibold text-foreground">{ev.action}</span>
                          <span className="shrink-0 font-mono text-[10px] text-muted-foreground">
                            {formatDateTime(ev.timestamp)}
                          </span>
                        </div>
                        <div className="mt-0.5 text-[11px] text-muted-foreground">
                          <span className="font-medium text-foreground/75">{ev.actor_role}</span> ·{" "}
                          {formatStatus(ev.entity_type)} #{ev.entity_id}
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="khata-sheet h-fit overflow-hidden lg:col-span-3">
              <div className="border-b border-border px-4 py-3.5">
                <h2 className="text-sm font-bold tracking-tight">{t("roleFeaturesTitle")}</h2>
                <p className="text-[11px] text-muted-foreground">{t("roleFeaturesDesc")}</p>
              </div>
              <div className="khata-scroll max-h-80 divide-y divide-border/75 overflow-y-auto">
                {roleNavItems.map((item) => (
                  <Link
                    key={item.key}
                    href={item.href}
                    className="group flex items-center justify-between gap-2 px-4 py-2.5 transition-colors hover:bg-surface-subtle/60"
                  >
                    <span className="truncate text-xs font-semibold text-foreground group-hover:text-primary">
                      {tNav(item.key)}
                    </span>
                    <ArrowUpRight className="h-3.5 w-3.5 shrink-0 text-muted-foreground group-hover:text-primary" />
                  </Link>
                ))}
              </div>
            </div>
          </section>
        </>
      )}
    </div>
  );
}
