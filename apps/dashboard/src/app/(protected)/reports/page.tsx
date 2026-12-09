"use client";

import React, { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Download, FileSpreadsheet, FileText } from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import {
  ApiError,
  apiFetch,
  type AuthStatus,
  type ReconciliationReportRecord,
  type ReportDataRecord,
  type ReportTypeKey,
} from "@/lib/api";
import { formatAgingBucket, formatNpr, formatShortDate } from "@/lib/format";
import {
  DashboardSkeleton,
  ErrorState,
  PageHeader,
  StatCell,
  StatusPill,
  TableSkeleton,
} from "@/components/ui/WorkspacePrimitives";

const REPORT_CATALOG: ReadonlyArray<{ key: ReportTypeKey; label: string; desc: string }> = [
  { key: "reconciliation", label: "Reconciliation", desc: "BUSY vs Ledger variance" },
  { key: "outstanding", label: "Outstanding", desc: "Open balances by customer" },
  { key: "due_overdue", label: "Due & Overdue", desc: "Bill ageing & disputes" },
  { key: "reminder_activity", label: "Reminder Activity", desc: "Queue & send history" },
  { key: "delivery_failure", label: "Delivery Failure", desc: "Failed & blocked sends" },
  { key: "import_sync_health", label: "Import & Sync Health", desc: "Jobs & BUSY freshness" },
  { key: "approval_exception", label: "Approval & Exception", desc: "Sign-off & dispute queue" },
  { key: "audit", label: "Audit Log", desc: "Tamper-evident hash chain" },
];

export default function ReportsPage() {
  const [reportType, setReportType] = useState<ReportTypeKey>("reconciliation");
  const [asOfDate, setAsOfDate] = useState("");
  const [viewMode, setViewMode] = useState<"party" | "invoice">("party");

  const { data: auth } = useQuery<AuthStatus>({
    queryKey: ["auth", "me"],
    queryFn: () => apiFetch<AuthStatus>("/auth/me"),
  });
  const canExport = Boolean(
    auth && ["owner_admin", "accounts_manager"].includes(auth.user.role),
  );

  const qs = asOfDate ? `?as_of_date=${encodeURIComponent(asOfDate)}` : "";
  const exportQs = asOfDate ? `&as_of_date=${encodeURIComponent(asOfDate)}` : "";

  const reconciliationQuery = useQuery<ReconciliationReportRecord, ApiError>({
    queryKey: ["reports", "reconciliation", asOfDate],
    queryFn: () => apiFetch<ReconciliationReportRecord>(`/reports/reconciliation${qs}`),
    enabled: reportType === "reconciliation",
  });

  const structuredQuery = useQuery<ReportDataRecord, ApiError>({
    queryKey: ["reports", "structured", reportType, asOfDate],
    queryFn: () => apiFetch<ReportDataRecord>(`/reports/${reportType}${qs}`),
    enabled: reportType !== "reconciliation",
  });

  const data = reconciliationQuery.data;

  const topPartyChart = useMemo(() => {
    if (!data) return [];
    return [...data.party_rows]
      .sort(
        (a, b) =>
          Number.parseFloat(b.computed_outstanding) - Number.parseFloat(a.computed_outstanding),
      )
      .slice(0, 7)
      .map((p) => ({
        name: p.display_name.length > 16 ? `${p.display_name.slice(0, 15)}…` : p.display_name,
        outstanding: Math.round(Number.parseFloat(p.computed_outstanding) * 100) / 100,
        paid: Math.round(Number.parseFloat(p.allocated_amount) * 100) / 100,
      }));
  }, [data]);

  const activeError =
    reportType === "reconciliation" ? reconciliationQuery.error : structuredQuery.error;

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="PDF §11.4 Operational Reporting & Exports"
        title="Reports & Export Centre"
        subtitle="8 audit-ready reports exported safely to UTF-8 CSV, styled XLSX, and Devanagari-capable PDF (with formula-injection protection)."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <label
              className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground"
              htmlFor="as-of-date"
            >
              As-of Date
            </label>
            <input
              id="as-of-date"
              type="date"
              value={asOfDate}
              onChange={(e) => setAsOfDate(e.target.value)}
              className="khata-input py-1 text-xs"
            />
            {canExport && (
              <>
                <a
                  href={`/api/v1/reports/${reportType}/export?format=csv${exportQs}`}
                  download
                  className="khata-btn-outline text-xs"
                >
                  <Download className="h-3.5 w-3.5 text-primary" />
                  CSV
                </a>
                <a
                  href={`/api/v1/reports/${reportType}/export?format=xlsx${exportQs}`}
                  download
                  className="khata-btn-outline text-xs"
                >
                  <FileSpreadsheet className="h-3.5 w-3.5 text-emerald-600" />
                  XLSX
                </a>
                <a
                  href={`/api/v1/reports/${reportType}/export?format=pdf${exportQs}`}
                  download
                  className="khata-btn-primary text-xs"
                >
                  <FileText className="h-3.5 w-3.5" />
                  PDF
                </a>
              </>
            )}
          </div>
        }
      />

      {/* 8-Report Selector Grid */}
      <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
        {REPORT_CATALOG.map((item) => {
          const active = reportType === item.key;
          return (
            <button
              key={item.key}
              type="button"
              onClick={() => setReportType(item.key)}
              className={`khata-sheet p-3.5 text-left transition-colors ${
                active
                  ? "border-primary bg-primary/[0.06] shadow-[inset_3px_0_0_hsl(var(--primary))]"
                  : "hover:bg-surface-subtle/60"
              }`}
            >
              <div className="text-xs font-bold text-foreground">{item.label}</div>
              <div className="mt-0.5 text-[11px] text-muted-foreground">{item.desc}</div>
            </button>
          );
        })}
      </div>

      {activeError && (
        <ErrorState
          message={activeError.message}
          onRetry={() =>
            void (reportType === "reconciliation"
              ? reconciliationQuery.refetch()
              : structuredQuery.refetch())
          }
        />
      )}

      {reportType === "reconciliation" ? (
        reconciliationQuery.isLoading || !data ? (
          <DashboardSkeleton />
        ) : (
          <>
            <section className="khata-strip grid-cols-1 sm:grid-cols-2 lg:grid-cols-4">
              <StatCell
                label={`Total Billed (${data.totals.total_invoices_count.toLocaleString("en-IN")} bills)`}
                value={formatNpr(data.totals.gross_invoice_amount)}
                subtext={`As of ${formatShortDate(data.totals.as_of_date)}`}
              />
              <StatCell
                label="Net Outstanding"
                value={formatNpr(data.totals.computed_net_outstanding)}
                subtext={`BUSY Pending: ${formatNpr(data.totals.busy_exported_pending_amount)}`}
                tone="primary"
              />
              <StatCell
                label="Receipts + Credits"
                value={formatNpr(data.totals.total_allocations_applied)}
                subtext={`Credits: ${formatNpr(data.totals.total_linked_credits)} • Unlinked: ${formatNpr(data.totals.total_unlinked_adjustments)}`}
                tone="success"
              />
              <StatCell
                label="Unapplied & Advance"
                value={formatNpr(data.totals.total_unapplied_receipts)}
                subtext={`Advances: ${formatNpr(data.totals.total_advance_receipts)} • ${
                  data.totals.reconciliation_balanced ? "Ledger Balanced ✓" : "Check Variance"
                }`}
                tone={data.totals.reconciliation_balanced ? "warning" : "danger"}
              />
            </section>

            {topPartyChart.length > 0 && (
              <section className="khata-sheet p-5">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3">
                  <div>
                    <h2 className="text-sm font-bold tracking-tight">
                      Top Customer Exposure vs Settled
                    </h2>
                    <p className="text-xs text-muted-foreground">
                      Highest open NPR balances paired with matched collections.
                    </p>
                  </div>
                  <StatusPill
                    label={
                      data.totals.reconciliation_balanced
                        ? "Matched to BUSY Pending"
                        : "Variance Detected"
                    }
                    tone={data.totals.reconciliation_balanced ? "success" : "warning"}
                  />
                </div>
                <div className="mt-4 h-56 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart
                      data={topPartyChart}
                      margin={{ top: 8, right: 12, left: 0, bottom: 4 }}
                    >
                      <CartesianGrid
                        strokeDasharray="3 3"
                        vertical={false}
                        stroke="hsl(var(--border))"
                      />
                      <XAxis
                        dataKey="name"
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
                        formatter={(val) => formatNpr(String(val ?? 0))}
                        contentStyle={{
                          backgroundColor: "hsl(var(--card))",
                          borderColor: "hsl(var(--border))",
                          borderRadius: "6px",
                          fontSize: "12px",
                        }}
                      />
                      <Legend wrapperStyle={{ fontSize: "11px" }} />
                      <Bar
                        dataKey="outstanding"
                        name="Net Balance"
                        fill="#C25934"
                        radius={[4, 4, 0, 0]}
                        maxBarSize={32}
                      />
                      <Bar
                        dataKey="paid"
                        name="Paid"
                        fill="#0F5C4D"
                        radius={[4, 4, 0, 0]}
                        maxBarSize={32}
                      />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </section>
            )}

            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="inline-flex rounded-md border border-border bg-surface-subtle p-1">
                <button
                  type="button"
                  onClick={() => setViewMode("party")}
                  className={`rounded px-3.5 py-1.5 text-xs font-semibold transition-colors ${
                    viewMode === "party"
                      ? "bg-card text-foreground shadow-sm"
                      : "text-muted-foreground hover:text-foreground"
                  }`}
                >
                  Customer Summary ({data.party_rows.length})
                </button>
                <button
                  type="button"
                  onClick={() => setViewMode("invoice")}
                  className={`rounded px-3.5 py-1.5 text-xs font-semibold transition-colors ${
                    viewMode === "invoice"
                      ? "bg-card text-foreground shadow-sm"
                      : "text-muted-foreground hover:text-foreground"
                  }`}
                >
                  Bill-by-Bill Breakdown ({data.invoice_rows.length})
                </button>
              </div>
            </div>

            <section className="khata-sheet overflow-x-auto">
              {viewMode === "party" ? (
                <table className="khata-table">
                  <thead>
                    <tr>
                      <th>Customer</th>
                      <th>Bills</th>
                      <th className="text-right">Billed</th>
                      <th className="text-right">Matched Paid</th>
                      <th className="text-right">Credits</th>
                      <th className="text-right">Net Balance</th>
                      <th className="text-right">BUSY Export</th>
                      <th className="text-right">Unapplied / Advance</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.party_rows.map((r) => (
                      <tr key={r.party_id}>
                        <td>
                          <div className="font-semibold">{r.display_name}</div>
                          <div className="font-mono text-[11px] text-muted-foreground">
                            {r.busy_party_code}
                          </div>
                        </td>
                        <td className="ledger-nums font-mono text-xs">{r.invoice_count}</td>
                        <td className="ledger-nums text-right font-mono">
                          {formatNpr(r.gross_invoice_amount, false)}
                        </td>
                        <td className="ledger-nums text-right font-mono text-emerald-700 dark:text-emerald-400">
                          {formatNpr(r.allocated_amount, false)}
                        </td>
                        <td className="ledger-nums text-right font-mono">
                          {formatNpr(r.linked_credit_amount, false)}
                        </td>
                        <td className="ledger-nums text-right font-mono font-bold text-primary">
                          {formatNpr(r.computed_outstanding)}
                        </td>
                        <td className="ledger-nums text-right font-mono text-muted-foreground">
                          {formatNpr(r.busy_pending_amount, false)}
                        </td>
                        <td className="ledger-nums text-right font-mono text-xs text-accent-warm">
                          {formatNpr(r.unapplied_payment_amount, false)} /{" "}
                          {formatNpr(r.advance_amount, false)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <table className="khata-table">
                  <thead>
                    <tr>
                      <th>Invoice</th>
                      <th>Customer</th>
                      <th>Ageing Status</th>
                      <th className="text-right">Billed</th>
                      <th className="text-right">Paid</th>
                      <th className="text-right">Net Balance</th>
                      <th className="text-right">BUSY Pending</th>
                      <th className="text-right">Difference</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.invoice_rows.slice(0, 200).map((r) => (
                      <tr key={r.invoice_id}>
                        <td>
                          <div className="font-mono font-semibold">{r.invoice_number}</div>
                          <div className="text-[11px] text-muted-foreground">
                            {formatShortDate(r.invoice_date)}
                          </div>
                        </td>
                        <td>{r.party_name}</td>
                        <td>
                          <StatusPill
                            label={formatAgingBucket(r.aging_bucket)}
                            tone={
                              r.aging_bucket === "current"
                                ? "success"
                                : r.aging_bucket === "1_7" || r.aging_bucket === "due_today"
                                  ? "warning"
                                  : "danger"
                            }
                          />
                        </td>
                        <td className="ledger-nums text-right font-mono">
                          {formatNpr(r.invoice_amount, false)}
                        </td>
                        <td className="ledger-nums text-right font-mono text-emerald-700 dark:text-emerald-400">
                          {formatNpr(r.allocated_amount, false)}
                        </td>
                        <td className="ledger-nums text-right font-mono font-bold text-primary">
                          {formatNpr(r.computed_outstanding)}
                        </td>
                        <td className="ledger-nums text-right font-mono text-muted-foreground">
                          {formatNpr(r.busy_pending_amount, false)}
                        </td>
                        <td className="ledger-nums text-right font-mono text-xs">
                          {formatNpr(r.variance_vs_busy, false)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </section>
          </>
        )
      ) : (
        <section className="khata-sheet overflow-x-auto">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-5 py-3.5">
            <div>
              <h2 className="text-sm font-bold tracking-tight">
                {structuredQuery.data?.title || "Report Preview"}
              </h2>
              <p className="text-xs text-muted-foreground">
                {structuredQuery.data?.subtitle || "Loading report rows..."}
              </p>
            </div>
            {structuredQuery.data && (
              <div className="flex flex-wrap gap-2">
                {Object.entries(structuredQuery.data.totals).map(([k, v]) => (
                  <StatusPill
                    key={k}
                    label={`${k.replaceAll("_", " ")}: ${String(v)}`}
                    tone="neutral"
                  />
                ))}
              </div>
            )}
          </div>
          <table className="khata-table">
            <thead>
              <tr>
                {(structuredQuery.data?.columns ?? []).map((col) => (
                  <th
                    key={col.key}
                    className={col.align === "right" ? "text-right" : ""}
                  >
                    {col.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {structuredQuery.isLoading ? (
                <TableSkeleton rows={10} cols={6} />
              ) : (structuredQuery.data?.rows.length ?? 0) === 0 ? (
                <tr>
                  <td
                    colSpan={Math.max(1, structuredQuery.data?.columns.length ?? 1)}
                    className="py-10 text-center text-xs text-muted-foreground"
                  >
                    No records matched this report period.
                  </td>
                </tr>
              ) : (
                (structuredQuery.data?.rows ?? []).slice(0, 300).map((row, rIdx) => (
                  <tr key={rIdx}>
                    {(structuredQuery.data?.columns ?? []).map((col) => (
                      <td
                        key={col.key}
                        className={`text-xs ${
                          col.align === "right" ? "ledger-nums text-right font-mono" : ""
                        }`}
                      >
                        {String(row[col.key] ?? "—")}
                      </td>
                    ))}
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </section>
      )}
    </div>
  );
}
