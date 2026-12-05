"use client";

import React, { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Receipt } from "lucide-react";

import { ApiError, apiFetch, type ReconciliationReportRecord } from "@/lib/api";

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
          <p className="text-xs text-muted-foreground">
            Party-wise and invoice-wise totals reconciled to BUSY source exports for the selected as-of date.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <label className="text-xs text-muted-foreground" htmlFor="as-of-date">
            As-of Date
          </label>
          <input
            id="as-of-date"
            type="date"
            value={asOfDate}
            onChange={(e) => setAsOfDate(e.target.value)}
            className="rounded-lg border border-border bg-card px-3 py-1.5 text-xs"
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
            <div className="rounded-xl border border-border bg-card p-4">
              <div className="text-xs text-muted-foreground">Gross Invoiced ({data.totals.total_invoices_count})</div>
              <div className="mt-1 font-mono text-lg font-bold">
                NPR {data.totals.gross_invoice_amount}
              </div>
            </div>
            <div className="rounded-xl border border-border bg-card p-4">
              <div className="text-xs text-muted-foreground">Computed Net Outstanding</div>
              <div className="mt-1 font-mono text-lg font-bold text-primary">
                NPR {data.totals.computed_net_outstanding}
              </div>
              <div className="mt-1 text-[11px] text-muted-foreground">
                BUSY Exported Pending: {data.totals.busy_exported_pending_amount}
              </div>
            </div>
            <div className="rounded-xl border border-border bg-card p-4">
              <div className="text-xs text-muted-foreground">Allocated Receipts + Credits</div>
              <div className="mt-1 font-mono text-lg font-bold text-emerald-500">
                NPR {data.totals.total_allocations_applied}
              </div>
              <div className="mt-1 text-[11px] text-muted-foreground">
                Linked Credits: {data.totals.total_linked_credits} • Unlinked Adj: {data.totals.total_unlinked_adjustments}
              </div>
            </div>
            <div className="rounded-xl border border-border bg-card p-4">
              <div className="text-xs text-muted-foreground">Unapplied / Advance Receipts</div>
              <div className="mt-1 font-mono text-lg font-bold text-amber-500">
                NPR {data.totals.total_unapplied_receipts}
              </div>
              <div className="mt-1 text-[11px] text-muted-foreground">
                Advances: {data.totals.total_advance_receipts} •{" "}
                {data.totals.reconciliation_balanced ? "Balanced ✓" : "Check Variance"}
              </div>
            </div>
          </section>

          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => setViewMode("party")}
              className={`rounded-lg px-3 py-1.5 text-xs font-medium ${
                viewMode === "party"
                  ? "bg-primary text-primary-foreground"
                  : "border border-border bg-card hover:bg-muted"
              }`}
            >
              Party-wise Totals ({data.party_rows.length})
            </button>
            <button
              type="button"
              onClick={() => setViewMode("invoice")}
              className={`rounded-lg px-3 py-1.5 text-xs font-medium ${
                viewMode === "invoice"
                  ? "bg-primary text-primary-foreground"
                  : "border border-border bg-card hover:bg-muted"
              }`}
            >
              Invoice-wise Breakdown ({data.invoice_rows.length})
            </button>
          </div>

          {viewMode === "party" ? (
            <section className="rounded-xl border border-border bg-card overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-border bg-muted/40 text-xs uppercase text-muted-foreground">
                  <tr>
                    <th className="px-4 py-2.5">Party</th>
                    <th className="px-4 py-2.5">Bills</th>
                    <th className="px-4 py-2.5">Gross Bill</th>
                    <th className="px-4 py-2.5">Allocated</th>
                    <th className="px-4 py-2.5">Credits</th>
                    <th className="px-4 py-2.5">Computed Out.</th>
                    <th className="px-4 py-2.5">BUSY Pending</th>
                    <th className="px-4 py-2.5">Unapplied / Adv</th>
                  </tr>
                </thead>
                <tbody>
                  {data.party_rows.map((r) => (
                    <tr key={r.party_id} className="border-b border-border last:border-none">
                      <td className="px-4 py-2.5 text-xs">
                        <div className="font-medium">{r.display_name}</div>
                        <div className="text-muted-foreground">{r.busy_party_code}</div>
                      </td>
                      <td className="px-4 py-2.5 text-xs">{r.invoice_count}</td>
                      <td className="px-4 py-2.5 font-mono text-xs">{r.gross_invoice_amount}</td>
                      <td className="px-4 py-2.5 font-mono text-xs text-emerald-500">
                        {r.allocated_amount}
                      </td>
                      <td className="px-4 py-2.5 font-mono text-xs">{r.linked_credit_amount}</td>
                      <td className="px-4 py-2.5 font-mono text-xs font-semibold">
                        {r.computed_outstanding}
                      </td>
                      <td className="px-4 py-2.5 font-mono text-xs">{r.busy_pending_amount}</td>
                      <td className="px-4 py-2.5 font-mono text-xs text-amber-500">
                        {r.unapplied_payment_amount} / {r.advance_amount}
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
                    <th className="px-4 py-2.5">Invoice</th>
                    <th className="px-4 py-2.5">Party</th>
                    <th className="px-4 py-2.5">Aging</th>
                    <th className="px-4 py-2.5">Bill</th>
                    <th className="px-4 py-2.5">Allocated</th>
                    <th className="px-4 py-2.5">Computed Out.</th>
                    <th className="px-4 py-2.5">BUSY Pending</th>
                    <th className="px-4 py-2.5">Variance</th>
                  </tr>
                </thead>
                <tbody>
                  {data.invoice_rows.slice(0, 200).map((r) => (
                    <tr key={r.invoice_id} className="border-b border-border last:border-none">
                      <td className="px-4 py-2.5 text-xs">
                        <div className="font-medium">{r.invoice_number}</div>
                        <div className="text-muted-foreground">{r.invoice_date}</div>
                      </td>
                      <td className="px-4 py-2.5 text-xs">{r.party_name}</td>
                      <td className="px-4 py-2.5 text-xs">{r.aging_bucket}</td>
                      <td className="px-4 py-2.5 font-mono text-xs">{r.invoice_amount}</td>
                      <td className="px-4 py-2.5 font-mono text-xs">{r.allocated_amount}</td>
                      <td className="px-4 py-2.5 font-mono text-xs font-semibold">
                        {r.computed_outstanding}
                      </td>
                      <td className="px-4 py-2.5 font-mono text-xs">{r.busy_pending_amount}</td>
                      <td className="px-4 py-2.5 font-mono text-xs">{r.variance_vs_busy}</td>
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