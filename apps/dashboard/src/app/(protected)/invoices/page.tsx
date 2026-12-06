"use client";

import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileText, Search, ShieldAlert } from "lucide-react";

import {
  ApiError,
  apiFetch,
  type AuthStatus,
  type InvoiceRecord,
} from "@/lib/api";
import { formatAgingBucket, formatNpr, formatShortDate, formatStatus } from "@/lib/format";

export default function InvoicesPage() {
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [bucketFilter, setBucketFilter] = useState("");
  const [disputeReason, setDisputeReason] = useState("Customer balance/quality claim under review");
  const [feedback, setFeedback] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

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

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight flex items-center gap-2">
          <FileText className="h-6 w-6 text-primary" />
          Invoices & Receivables Ledger
        </h1>
        <p className="text-xs text-muted-foreground">
          Decimal-exact balances: outstanding = bill amount − active allocations − linked credits.
        </p>
      </div>

      {feedback && (
        <div className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 p-3 text-sm text-emerald-500">
          {feedback}
        </div>
      )}
      {errorMsg && (
        <div className="rounded-lg border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
          {errorMsg}
        </div>
      )}

      <div className="flex flex-wrap gap-3">
        <div className="relative flex-1 min-w-[220px]">
          <Search className="absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search invoice no., voucher key, or party..."
            className="w-full rounded-lg border border-border bg-card pl-9 pr-3 py-2 text-sm"
          />
        </div>
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded-lg border border-border bg-card px-3 py-2 text-sm"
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
          className="rounded-lg border border-border bg-card px-3 py-2 text-sm"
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
            className="rounded-lg border border-border bg-card px-3 py-2 text-xs w-60"
          />
        )}
      </div>

      <section className="rounded-xl border border-border bg-card overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-border bg-muted/40 text-xs uppercase text-muted-foreground">
            <tr>
              <th className="px-4 py-2.5">Invoice</th>
              <th className="px-4 py-2.5">Party</th>
              <th className="px-4 py-2.5">Due / Aging</th>
              <th className="px-4 py-2.5">Bill (NPR)</th>
              <th className="px-4 py-2.5">Allocated</th>
              <th className="px-4 py-2.5">Adj Net</th>
              <th className="px-4 py-2.5">Outstanding</th>
              <th className="px-4 py-2.5">Status</th>
              {canDispute && <th className="px-4 py-2.5">Action</th>}
            </tr>
          </thead>
          <tbody>
            {isLoading ? (
              <tr>
                <td colSpan={canDispute ? 9 : 8} className="px-4 py-6 text-center text-muted-foreground">
                  Loading invoices...
                </td>
              </tr>
            ) : invoices.length === 0 ? (
              <tr>
                <td colSpan={canDispute ? 9 : 8} className="px-4 py-6 text-center text-muted-foreground">
                  No invoices found.
                </td>
              </tr>
            ) : (
              invoices.map((inv) => (
                <tr key={inv.id} className="border-b border-border last:border-none hover:bg-muted/30">
                  <td className="px-4 py-2.5">
                    <div className="font-medium">{inv.invoice_number}</div>
                    <div className="font-mono text-[11px] text-muted-foreground">
                      {inv.busy_voucher_key}
                    </div>
                  </td>
                  <td className="px-4 py-2.5">
                    <div className="font-medium">{inv.party_name}</div>
                    <div className="text-xs text-muted-foreground">{inv.party_code}</div>
                  </td>
                  <td className="px-4 py-2.5 text-xs">
                    <div>{formatShortDate(inv.due_date)}</div>
                    <span className="rounded-full bg-muted px-2 py-0.5 text-[11px]">
                      {formatAgingBucket(inv.aging_bucket)}
                    </span>
                  </td>
                  <td className="px-4 py-2.5 tabular-nums text-xs">
                    {formatNpr(inv.invoice_amount, false)}
                  </td>
                  <td className="px-4 py-2.5 tabular-nums text-xs text-emerald-600 dark:text-emerald-400">
                    {formatNpr(inv.allocated_amount, false)}
                  </td>
                  <td className="px-4 py-2.5 tabular-nums text-xs">
                    {formatNpr(inv.linked_adjustment_net, false)}
                  </td>
                  <td className="px-4 py-2.5 tabular-nums font-semibold">
                    {formatNpr(inv.outstanding_amount)}
                  </td>
                  <td className="px-4 py-2.5 text-xs">
                    <span
                      className={`rounded-full px-2.5 py-0.5 font-medium ${
                        inv.is_disputed
                          ? "bg-destructive/15 text-destructive"
                          : inv.status === "paid"
                            ? "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400"
                            : "bg-muted text-foreground"
                      }`}
                    >
                      {formatStatus(inv.status)}
                    </span>
                  </td>
                  {canDispute && (
                    <td className="px-4 py-2.5 text-xs">
                      <button
                        type="button"
                        onClick={() =>
                          disputeMutation.mutate({ id: inv.id, is_disputed: !inv.is_disputed })
                        }
                        className="inline-flex items-center gap-1 rounded border border-border px-2 py-1 hover:bg-muted"
                      >
                        <ShieldAlert className="h-3.5 w-3.5" />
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