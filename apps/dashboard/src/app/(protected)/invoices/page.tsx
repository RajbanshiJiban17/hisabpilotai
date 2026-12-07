"use client";

import React, { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Search, ShieldAlert } from "lucide-react";

import {
  ApiError,
  apiFetch,
  type AuthStatus,
  type InvoiceRecord,
} from "@/lib/api";
import { formatAgingBucket, formatNpr, formatShortDate, formatStatus } from "@/lib/format";
import {
  NoticeBar,
  PageHeader,
  StatCell,
  StatusPill,
} from "@/components/ui/WorkspacePrimitives";

export default function InvoicesPage() {
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [bucketFilter, setBucketFilter] = useState("");
  const [disputeReason, setDisputeReason] = useState("Customer balance/quality claim under review");
  const [feedback, setFeedback] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    const param = new URLSearchParams(window.location.search).get("aging_bucket");
    if (param) setBucketFilter(param);
  }, []);

  const { data: auth } = useQuery<AuthStatus>({
    queryKey: ["auth", "me"],
    queryFn: () => apiFetch<AuthStatus>("/auth/me"),
  });
  const canDispute = Boolean(
    auth && ["owner_admin", "accounts_manager"].includes(auth.user.role),
  );

  const params = new URLSearchParams();
  if (search.trim()) params.set("q", search.trim());
  if (statusFilter) params.set("status", statusFilter);
  if (bucketFilter) params.set("aging_bucket", bucketFilter);
  const qs = params.toString();

  const { data: invoices = [], isLoading } = useQuery<InvoiceRecord[], ApiError>({
    queryKey: ["invoices", search, statusFilter, bucketFilter],
    queryFn: () => apiFetch<InvoiceRecord[]>(`/invoices${qs ? `?${qs}` : ""}`),
  });

  const disputeMutation = useMutation({
    mutationFn: ({ id, is_disputed }: { id: number; is_disputed: boolean }) =>
      apiFetch<InvoiceRecord>(`/invoices/${id}/dispute`, {
        method: "POST",
        body: JSON.stringify({
          is_disputed,
          reason: is_disputed ? disputeReason : "Dispute resolved by authorized operator",
        }),
      }),
    onSuccess: (res) => {
      setErrorMsg(null);
      setFeedback(`Invoice ${res.invoice_number} updated to ${res.status}.`);
      void queryClient.invalidateQueries({ queryKey: ["invoices"] });
      void queryClient.invalidateQueries({ queryKey: ["exceptions"] });
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const summary = useMemo(() => {
    let totalOutstanding = 0;
    let disputedCount = 0;
    let openCount = 0;
    for (const inv of invoices) {
      totalOutstanding += Number.parseFloat(inv.outstanding_amount) || 0;
      if (inv.is_disputed) disputedCount += 1;
      if (inv.status === "open" || inv.status === "partial") openCount += 1;
    }
    return { totalOutstanding, disputedCount, openCount };
  }, [invoices]);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Sales Ledger & Ageing"
        title="Invoices & Receivables Ledger"
        subtitle="Decimal-exact balances: outstanding = bill amount − active allocations − linked credits."
      />

      <section className="khata-strip grid-cols-1 sm:grid-cols-3">
        <StatCell label="Visible Invoices" value={invoices.length.toLocaleString("en-IN")} />
        <StatCell
          label="Open / Partial Bills"
          value={summary.openCount.toLocaleString("en-IN")}
          tone="primary"
        />
        <StatCell
          label="View Outstanding"
          value={formatNpr(summary.totalOutstanding.toFixed(2))}
          subtext={
            summary.disputedCount > 0 ? `${summary.disputedCount} disputed hold(s)` : "No active holds in view"
          }
          tone={summary.disputedCount > 0 ? "warning" : "success"}
        />
      </section>

      {feedback && (
        <NoticeBar tone="success" onDismiss={() => setFeedback(null)}>
          {feedback}
        </NoticeBar>
      )}
      {errorMsg && (
        <NoticeBar tone="danger" onDismiss={() => setErrorMsg(null)}>
          {errorMsg}
        </NoticeBar>
      )}

      <div className="khata-sheet flex flex-wrap items-center gap-3 p-3.5">
        <div className="relative min-w-[220px] flex-1">
          <Search className="absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search invoice no., voucher key, or party..."
            className="khata-input w-full pl-9"
          />
        </div>
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="khata-input text-xs"
        >
          <option value="">All statuses</option>
          <option value="open">Open</option>
          <option value="partial">Partial</option>
          <option value="paid">Paid</option>
          <option value="disputed">Disputed</option>
        </select>
        <select
          value={bucketFilter}
          onChange={(e) => setBucketFilter(e.target.value)}
          className="khata-input text-xs"
        >
          <option value="">All aging buckets</option>
          <option value="upcoming">Upcoming</option>
          <option value="due_today">Due Today</option>
          <option value="1-7">1-7 days overdue</option>
          <option value="8-15">8-15 days overdue</option>
          <option value="16-30">16-30 days overdue</option>
          <option value="31-60">31-60 days overdue</option>
          <option value="60+">60+ days overdue</option>
          <option value="due_date_missing">Due Date Missing</option>
        </select>
        {canDispute && (
          <input
            type="text"
            value={disputeReason}
            onChange={(e) => setDisputeReason(e.target.value)}
            placeholder="Dispute reason"
            className="khata-input w-64 text-xs"
          />
        )}
      </div>

      <section className="khata-sheet overflow-x-auto">
        <table className="khata-table">
          <thead>
            <tr>
              <th>Invoice</th>
              <th>Party</th>
              <th>Due / Aging</th>
              <th className="text-right">Bill (NPR)</th>
              <th className="text-right">Allocated</th>
              <th className="text-right">Adj Net</th>
              <th className="text-right">Outstanding</th>
              <th>Status</th>
              {canDispute && <th className="text-right">Action</th>}
            </tr>
          </thead>
          <tbody>
            {isLoading ? (
              <tr>
                <td
                  colSpan={canDispute ? 9 : 8}
                  className="py-8 text-center text-xs text-muted-foreground"
                >
                  Loading invoices...
                </td>
              </tr>
            ) : invoices.length === 0 ? (
              <tr>
                <td
                  colSpan={canDispute ? 9 : 8}
                  className="py-8 text-center text-xs text-muted-foreground"
                >
                  No invoices found.
                </td>
              </tr>
            ) : (
              invoices.map((inv) => (
                <tr key={inv.id}>
                  <td>
                    <div className="font-mono font-semibold text-foreground">
                      {inv.invoice_number}
                    </div>
                    <div className="font-mono text-[11px] text-muted-foreground">
                      {inv.busy_voucher_key}
                    </div>
                  </td>
                  <td>
                    <div className="font-medium">{inv.party_name}</div>
                    <div className="font-mono text-[11px] text-muted-foreground">
                      {inv.party_code}
                    </div>
                  </td>
                  <td className="text-xs">
                    <div className="mb-1 text-foreground">{formatShortDate(inv.due_date)}</div>
                    <StatusPill
                      label={formatAgingBucket(inv.aging_bucket)}
                      tone={
                        inv.aging_bucket === "current" || inv.aging_bucket === "upcoming"
                          ? "neutral"
                          : inv.aging_bucket === "due_today" || inv.aging_bucket === "1-7"
                            ? "warning"
                            : "danger"
                      }
                    />
                  </td>
                  <td className="ledger-nums text-right font-mono text-xs">
                    {formatNpr(inv.invoice_amount, false)}
                  </td>
                  <td className="ledger-nums text-right font-mono text-xs text-emerald-700 dark:text-emerald-400">
                    {formatNpr(inv.allocated_amount, false)}
                  </td>
                  <td className="ledger-nums text-right font-mono text-xs">
                    {formatNpr(inv.linked_adjustment_net, false)}
                  </td>
                  <td className="ledger-nums text-right font-mono font-bold text-primary">
                    {formatNpr(inv.outstanding_amount)}
                  </td>
                  <td>
                    <StatusPill
                      label={formatStatus(inv.status)}
                      tone={
                        inv.is_disputed
                          ? "danger"
                          : inv.status === "paid"
                            ? "success"
                            : "neutral"
                      }
                    />
                  </td>
                  {canDispute && (
                    <td className="text-right">
                      <button
                        type="button"
                        onClick={() =>
                          disputeMutation.mutate({ id: inv.id, is_disputed: !inv.is_disputed })
                        }
                        className="khata-btn-outline text-[11px]"
                      >
                        <ShieldAlert className="h-3.5 w-3.5 text-accent-warm" />
                        {inv.is_disputed ? "Clear" : "Dispute"}
                      </button>
                    </td>
                  )}
                </tr>
              ))
            )}
          </tbody>
        </table>
      </section>
    </div>
  );
}
