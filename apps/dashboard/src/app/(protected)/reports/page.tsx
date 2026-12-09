"use client";

import React, { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { ApiError, apiFetch, type ReconciliationReportRecord } from "@/lib/api";
import { formatAgingBucket, formatNpr, formatShortDate } from "@/lib/format";
import {
  DashboardSkeleton,
  ErrorState,
  PageHeader,
  StatCell,
  StatusPill,
} from "@/components/ui/WorkspacePrimitives";

export default function ReportsPage() {
  const [asOfDate, setAsOfDate] = useState("");
  const [viewMode, setViewMode] = useState<"party" | "invoice">("party");

  const qs = asOfDate ? `?as_of_date=${encodeURIComponent(asOfDate)}` : "";
  const { data, isLoading, error, refetch } = useQuery<ReconciliationReportRecord, ApiError>({
    queryKey: ["reports", "reconciliation", asOfDate],
    queryFn: () => apiFetch<ReconciliationReportRecord>(`/reports/reconciliation${qs}`),
  });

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

  if (error) {
    return <ErrorState message={error.message} onRetry={() => void refetch()} />;
  }

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Reconciliation Statement"
        title="BUSY vs Ledger Reconciliation"
        subtitle="Customer and bill totals compared directly against your BUSY export for the selected accounting date."
        actions={
          <div className="flex items-center gap-2">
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
          </div>
        }
      />

      {isLoading || !data ? (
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
              subtext={`Advances: ${formatNpr(data.totals.total_advance_receipts)} • ${data.totals.reconciliation_balanced ? "Ledger Balanced ✓" : "Check Variance"
                }`}
              tone={data.totals.reconciliation_balanced ? "warning" : "danger"}
            />
          </section>

          {topPartyChart.length > 0 && (
            <section className="khata-sheet p-5">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3">
                <div>
                  <h2 className="text-sm font-bold tracking-tight">Top Customer Exposure vs Settled</h2>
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
                className={`rounded px-3.5 py-1.5 text-xs font-semibold transition-colors ${viewMode === "party"
                  ? "bg-card text-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground"
                  }`}
              >
                Customer Summary ({data.party_rows.length})
              </button>
              <button
                type="button"
                onClick={() => setViewMode("invoice")}
                className={`rounded px-3.5 py-1.5 text-xs font-semibold transition-colors ${viewMode === "invoice"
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
      )}
    </div>
  );
}