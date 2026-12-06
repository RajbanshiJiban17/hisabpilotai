"use client";

import React, { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Receipt } from "lucide-react";

import { ApiError, apiFetch, type ReconciliationReportRecord } from "@/lib/api";
import { formatAgingBucket, formatNpr, formatShortDate } from "@/lib/format";

export default function ReportsPage() {
  const [asOfDate, setAsOfDate] = useState("");
  const [viewMode, setViewMode] = useState<"party" | "invoice">("party");

  const qs = asOfDate ? `?as_of_date=${encodeURIComponent(asOfDate)}` : "";
  const { data, isLoading, error } = useQuery<ReconciliationReportRecord, ApiError>({
    queryKey: ["reports", "reconciliation", asOfDate],
    queryFn: () => apiFetch<ReconciliationReportRecord>(`/reports/reconciliation${qs}`),
  });

  if (error) {
    return (
      <div className="rounded-lg border border-destructive/40 bg-destructive/10 p-4 text-sm text-destructive">
        {error.message}
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight flex items-center gap-2">
            <Receipt className="h-6 w-6 text-primary" />
            Reconciliation Report
          </h1>
          <p className="text-sm text-muted-foreground">
            Customer and bill totals compared directly against your BUSY export for the selected date.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <label className="text-xs font-medium text-muted-foreground" htmlFor="as-of-date">
            As-of Date
          </label>
          <input
            id="as-of-date"
            type="date"
            value={asOfDate}
            onChange={(e) => setAsOfDate(e.target.value)}
            className="rounded-lg border border-border bg-card px-3 py-1.5 text-sm"
          />
        </div>
      </div>

      {isLoading || !data ? (
        <div className="rounded-xl border border-border bg-card p-6 text-sm text-muted-foreground">
          Loading reconciliation report...
        </div>
      ) : (
        <>
          <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-xl border border-border bg-card p-5">
              <div className="text-xs font-medium text-muted-foreground">
                Total Billed ({data.totals.total_invoices_count.toLocaleString("en-IN")} bills)
              </div>
              <div className="mt-1.5 text-lg font-bold">
                {formatNpr(data.totals.gross_invoice_amount)}
              </div>
              <div className="mt-1 text-xs text-muted-foreground">
                As of {formatShortDate(data.totals.as_of_date)}
              </div>
            </div>

            <div className="rounded-xl border border-border bg-card p-5">
              <div className="text-xs font-medium text-muted-foreground">Net Outstanding</div>
              <div className="mt-1.5 text-lg font-bold text-primary">
                {formatNpr(data.totals.computed_net_outstanding)}
              </div>
              <div className="mt-1 text-xs text-muted-foreground">
                BUSY Pending: {formatNpr(data.totals.busy_exported_pending_amount)}
              </div>
            </div>

            <div className="rounded-xl border border-border bg-card p-5">
              <div className="text-xs font-medium text-muted-foreground">
                Receipts Matched + Credits
              </div>
              <div className="mt-1.5 text-lg font-bold text-emerald-600 dark:text-emerald-400">
                {formatNpr(data.totals.total_allocations_applied)}
              </div>
              <div className="mt-1 text-xs text-muted-foreground">
                Credits: {formatNpr(data.totals.total_linked_credits)} • Unlinked:{" "}
                {formatNpr(data.totals.total_unlinked_adjustments)}
              </div>
            </div>

            <div className="rounded-xl border border-border bg-card p-5">
              <div className="text-xs font-medium text-muted-foreground">
                Unapplied & Advance Receipts
              </div>
              <div className="mt-1.5 text-lg font-bold text-amber-600 dark:text-amber-400">
                {formatNpr(data.totals.total_unapplied_receipts)}
              </div>
              <div className="mt-1 text-xs text-muted-foreground">
                Advances: {formatNpr(data.totals.total_advance_receipts)} •{" "}
                {data.totals.reconciliation_balanced ? "Ledger Balanced ✓" : "Check Variance"}
              </div>
            </div>
          </section>

          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => setViewMode("party")}
              className={`rounded-lg px-4 py-2 text-xs font-semibold ${
                viewMode === "party"
                  ? "bg-primary text-primary-foreground"
                  : "border border-border bg-card hover:bg-muted"
              }`}
            >
              Customer Summary ({data.party_rows.length})
            </button>
            <button
              type="button"
              onClick={() => setViewMode("invoice")}
              className={`rounded-lg px-4 py-2 text-xs font-semibold ${
                viewMode === "invoice"
                  ? "bg-primary text-primary-foreground"
                  : "border border-border bg-card hover:bg-muted"
              }`}
            >
              Bill-by-Bill Breakdown ({data.invoice_rows.length})
            </button>
          </div>

          {viewMode === "party" ? (
            <section className="rounded-xl border border-border bg-card overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-border bg-muted/40 text-xs uppercase text-muted-foreground">
                  <tr>
                    <th className="px-4 py-3">Customer</th>
                    <th className="px-4 py-3">Bills</th>
                    <th className="px-4 py-3 text-right">Billed</th>
                    <th className="px-4 py-3 text-right">Matched Paid</th>
                    <th className="px-4 py-3 text-right">Credits</th>
                    <th className="px-4 py-3 text-right">Net Balance</th>
                    <th className="px-4 py-3 text-right">BUSY Export</th>
                    <th className="px-4 py-3 text-right">Unapplied / Advance</th>
                  </tr>
                </thead>
                <tbody>
                  {data.party_rows.map((r) => (
                    <tr
                      key={r.party_id}
                      className="border-b border-border last:border-none hover:bg-muted/30"
                    >
                      <td className="px-4 py-3">
                        <div className="font-medium">{r.display_name}</div>
                        <div className="text-xs text-muted-foreground">{r.busy_party_code}</div>
                      </td>
                      <td className="px-4 py-3 text-sm">{r.invoice_count}</td>
                      <td className="px-4 py-3 text-right tabular-nums">
                        {formatNpr(r.gross_invoice_amount, false)}
                      </td>
                      <td className="px-4 py-3 text-right tabular-nums text-emerald-600 dark:text-emerald-400">
                        {formatNpr(r.allocated_amount, false)}
                      </td>
                      <td className="px-4 py-3 text-right tabular-nums">
                        {formatNpr(r.linked_credit_amount, false)}
                      </td>
                      <td className="px-4 py-3 text-right tabular-nums font-semibold">
                        {formatNpr(r.computed_outstanding)}
                      </td>
                      <td className="px-4 py-3 text-right tabular-nums text-muted-foreground">
                        {formatNpr(r.busy_pending_amount, false)}
                      </td>
                      <td className="px-4 py-3 text-right tabular-nums text-xs text-amber-600 dark:text-amber-400">
                        {formatNpr(r.unapplied_payment_amount, false)} /{" "}
                        {formatNpr(r.advance_amount, false)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          ) : (
            <section className="rounded-xl border border-border bg-card overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-border bg-muted/40 text-xs uppercase text-muted-foreground">
                  <tr>
                    <th className="px-4 py-3">Invoice</th>
                    <th className="px-4 py-3">Customer</th>
                    <th className="px-4 py-3">Ageing Status</th>
                    <th className="px-4 py-3 text-right">Billed</th>
                    <th className="px-4 py-3 text-right">Paid</th>
                    <th className="px-4 py-3 text-right">Net Balance</th>
                    <th className="px-4 py-3 text-right">BUSY Pending</th>
                    <th className="px-4 py-3 text-right">Difference</th>
                  </tr>
                </thead>
                <tbody>
                  {data.invoice_rows.slice(0, 200).map((r) => (
                    <tr
                      key={r.invoice_id}
                      className="border-b border-border last:border-none hover:bg-muted/30"
                    >
                      <td className="px-4 py-3">
                        <div className="font-medium">{r.invoice_number}</div>
                        <div className="text-xs text-muted-foreground">
                          {formatShortDate(r.invoice_date)}
                        </div>
                      </td>
                      <td className="px-4 py-3 text-sm">{r.party_name}</td>
                      <td className="px-4 py-3">
                        <span className="rounded-full bg-muted px-2.5 py-0.5 text-xs font-medium">
                          {formatAgingBucket(r.aging_bucket)}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-right tabular-nums">
                        {formatNpr(r.invoice_amount, false)}
                      </td>
                      <td className="px-4 py-3 text-right tabular-nums text-emerald-600 dark:text-emerald-400">
                        {formatNpr(r.allocated_amount, false)}
                      </td>
                      <td className="px-4 py-3 text-right tabular-nums font-semibold">
                        {formatNpr(r.computed_outstanding)}
                      </td>
                      <td className="px-4 py-3 text-right tabular-nums text-muted-foreground">
                        {formatNpr(r.busy_pending_amount, false)}
                      </td>
                      <td className="px-4 py-3 text-right tabular-nums text-xs">
                        {formatNpr(r.variance_vs_busy, false)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          )}
        </>
      )}
    </div>
  );
}