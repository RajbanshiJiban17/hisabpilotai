"use client";

import React, { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { RefreshCw, Search } from "lucide-react";

import {
  ApiError,
  apiFetch,
  type AdjustmentRecord,
  type AuthStatus,
  type InvoiceRecord,
  type PaymentRecord,
  type ReconcileRunRecord,
} from "@/lib/api";
import { formatNpr, formatShortDate, formatStatus } from "@/lib/format";
import {
  DataTablePagination,
  NoticeBar,
  PageHeader,
  paginateSlice,
  TableSearchInput,
} from "@/components/ui/WorkspacePrimitives";

export default function PaymentsPage() {
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [advanceOnly, setAdvanceOnly] = useState(false);
  const [allocPaymentId, setAllocPaymentId] = useState<number | null>(null);
  const [allocInvoiceId, setAllocInvoiceId] = useState("");
  const [allocAmount, setAllocAmount] = useState("");
  const [allocNotes, setAllocNotes] = useState("");
  const [linkAdjId, setLinkAdjId] = useState<number | null>(null);
  const [linkInvId, setLinkInvId] = useState("");
  const [feedback, setFeedback] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [payPage, setPayPage] = useState(1);
  const [payPageSize, setPayPageSize] = useState(15);
  const [adjSearch, setAdjSearch] = useState("");
  const [adjPage, setAdjPage] = useState(1);
  const [adjPageSize, setAdjPageSize] = useState(15);

  const { data: auth } = useQuery<AuthStatus>({
    queryKey: ["auth", "me"],
    queryFn: () => apiFetch<AuthStatus>("/auth/me"),
  });
  const canReconcile = Boolean(
    auth && ["owner_admin", "accounts_manager"].includes(auth.user.role),
  );

  const params = new URLSearchParams();
  params.set("limit", "500");
  if (search.trim()) params.set("q", search.trim());
  if (statusFilter) params.set("status", statusFilter);
  if (advanceOnly) params.set("is_advance", "true");
  const qs = params.toString();

  const { data: payments = [], isLoading } = useQuery<PaymentRecord[], ApiError>({
    queryKey: ["payments", search, statusFilter, advanceOnly],
    queryFn: () => apiFetch<PaymentRecord[]>(`/payments${qs ? `?${qs}` : ""}`),
  });

  const { data: adjustments = [] } = useQuery<AdjustmentRecord[], ApiError>({
    queryKey: ["payments", "adjustments"],
    queryFn: () => apiFetch<AdjustmentRecord[]>("/payments/adjustments"),
  });

  const pagedPayments = useMemo(
    () => paginateSlice(payments, payPage, payPageSize),
    [payments, payPage, payPageSize],
  );

  const filteredAdjustments = useMemo(() => {
    const term = adjSearch.trim().toLowerCase();
    if (!term) return adjustments;
    return adjustments.filter(
      (adj) =>
        adj.source_reference.toLowerCase().includes(term) ||
        adj.party_name.toLowerCase().includes(term) ||
        adj.party_code.toLowerCase().includes(term) ||
        (adj.invoice_number || "").toLowerCase().includes(term),
    );
  }, [adjustments, adjSearch]);

  const pagedAdjustments = useMemo(
    () => paginateSlice(filteredAdjustments, adjPage, adjPageSize),
    [filteredAdjustments, adjPage, adjPageSize],
  );

  const { data: openInvoices = [] } = useQuery<InvoiceRecord[], ApiError>({
    queryKey: ["invoices", "open-for-alloc"],
    queryFn: () => apiFetch<InvoiceRecord[]>("/invoices?limit=250"),
    enabled: canReconcile,
  });

  const reconcileMutation = useMutation({
    mutationFn: () => apiFetch<ReconcileRunRecord>("/payments/reconcile", { method: "POST" }),
    onSuccess: (res) => {
      setErrorMsg(null);
      setFeedback(
        `Reconciled ${res.processed_payments} payments: +${res.exact_allocations_created} exact allocations, ${res.ambiguous_count} ambiguous, ${res.unmatched_count} unmatched, ${res.advance_count} advances.`,
      );
      void queryClient.invalidateQueries({ queryKey: ["payments"] });
      void queryClient.invalidateQueries({ queryKey: ["invoices"] });
      void queryClient.invalidateQueries({ queryKey: ["exceptions"] });
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const allocateMutation = useMutation({
    mutationFn: () =>
      apiFetch<PaymentRecord>(`/payments/${allocPaymentId}/allocate`, {
        method: "POST",
        body: JSON.stringify({
          invoice_id: Number.parseInt(allocInvoiceId, 10),
          amount: allocAmount.trim() ? allocAmount.trim() : null,
          notes: allocNotes,
        }),
      }),
    onSuccess: (res) => {
      setErrorMsg(null);
      setFeedback(`Allocated receipt ${res.busy_receipt_key} (remaining unallocated: ${res.unallocated_amount}).`);
      setAllocPaymentId(null);
      setAllocInvoiceId("");
      setAllocAmount("");
      setAllocNotes("");
      void queryClient.invalidateQueries({ queryKey: ["payments"] });
      void queryClient.invalidateQueries({ queryKey: ["invoices"] });
      void queryClient.invalidateQueries({ queryKey: ["exceptions"] });
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const reverseMutation = useMutation({
    mutationFn: (allocationId: number) =>
      apiFetch<PaymentRecord>(`/payments/allocations/${allocationId}/reverse`, {
        method: "POST",
        body: JSON.stringify({ reason: "Operator reversed allocation" }),
      }),
    onSuccess: () => {
      setErrorMsg(null);
      setFeedback("Allocation reversed cleanly.");
      void queryClient.invalidateQueries({ queryKey: ["payments"] });
      void queryClient.invalidateQueries({ queryKey: ["invoices"] });
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const linkAdjMutation = useMutation({
    mutationFn: () =>
      apiFetch<AdjustmentRecord>(`/payments/adjustments/${linkAdjId}/link`, {
        method: "POST",
        body: JSON.stringify({ invoice_id: Number.parseInt(linkInvId, 10) }),
      }),
    onSuccess: (res) => {
      setErrorMsg(null);
      setFeedback(`Linked ${res.source_reference} to ${res.invoice_number}.`);
      setLinkAdjId(null);
      setLinkInvId("");
      void queryClient.invalidateQueries({ queryKey: ["payments"] });
      void queryClient.invalidateQueries({ queryKey: ["invoices"] });
      void queryClient.invalidateQueries({ queryKey: ["exceptions"] });
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Receipts & Allocation"
        title="Payments & Reconciliation"
        subtitle="Exact references auto-allocate cleanly; ambiguous or advance receipts stay separate without guessing."
        actions={
          canReconcile && (
            <button
              type="button"
              onClick={() => reconcileMutation.mutate()}
              disabled={reconcileMutation.isPending}
              className="khata-btn-primary"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${reconcileMutation.isPending ? "animate-spin" : ""}`}
              />
              Run Reconciliation
            </button>
          )
        }
      />

      {feedback && <NoticeBar tone="success">{feedback}</NoticeBar>}
      {errorMsg && <NoticeBar tone="danger">{errorMsg}</NoticeBar>}

      <div className="khata-sheet flex flex-wrap items-center gap-3 p-3.5">
        <div className="relative min-w-[220px] flex-1">
          <Search className="absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" />
          <input
            type="text"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPayPage(1);
            }}
            placeholder="Search receipt key, reference, or party..."
            className="khata-input w-full pl-9"
          />
        </div>
        <select
          value={statusFilter}
          onChange={(e) => {
            setStatusFilter(e.target.value);
            setPayPage(1);
          }}
          className="khata-input text-xs"
        >
          <option value="">All statuses</option>
          <option value="matched">Matched</option>
          <option value="partial">Partial</option>
          <option value="ambiguous">Ambiguous</option>
          <option value="unmatched">Unmatched</option>
        </select>
        <label className="inline-flex items-center gap-2 text-xs font-medium">
          <input
            type="checkbox"
            checked={advanceOnly}
            onChange={(e) => {
              setAdvanceOnly(e.target.checked);
              setPayPage(1);
            }}
          />
          Advance receipts only
        </label>
      </div>

      {allocPaymentId !== null && (
        <section className="rounded-xl border border-primary/40 bg-card p-4 space-y-3">
          <h2 className="text-sm font-semibold">Manual Allocation — Payment #{allocPaymentId}</h2>
          <div className="grid gap-3 sm:grid-cols-4">
            <select
              value={allocInvoiceId}
              onChange={(e) => setAllocInvoiceId(e.target.value)}
              className="rounded border border-border bg-background px-2.5 py-2 text-xs sm:col-span-2"
            >
              <option value="">Select open invoice...</option>
              {openInvoices
                .filter((i) => Number(i.outstanding_amount) > 0 && !i.is_disputed)
                .map((inv) => (
                  <option key={inv.id} value={inv.id}>
                    {inv.invoice_number} — {inv.party_name} (Out: {inv.outstanding_amount})
                  </option>
                ))}
            </select>
            <input
              value={allocAmount}
              onChange={(e) => setAllocAmount(e.target.value)}
              placeholder="Amount (blank = max safe)"
              className="rounded border border-border bg-background px-2.5 py-2 text-xs"
            />
            <input
              value={allocNotes}
              onChange={(e) => setAllocNotes(e.target.value)}
              placeholder="Notes"
              className="rounded border border-border bg-background px-2.5 py-2 text-xs"
            />
          </div>
          <div className="flex gap-2">
            <button
              type="button"
              disabled={!allocInvoiceId || allocateMutation.isPending}
              onClick={() => allocateMutation.mutate()}
              className="rounded bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground"
            >
              Confirm Allocation
            </button>
            <button
              type="button"
              onClick={() => setAllocPaymentId(null)}
              className="rounded border border-border px-3 py-1.5 text-xs"
            >
              Cancel
            </button>
          </div>
        </section>
      )}

      <section className="khata-sheet overflow-hidden">
        <div className="khata-table-viewport">
        <table className="khata-table khata-table-compact">
          <thead>
            <tr>
              <th>Receipt</th>
              <th>Party</th>
              <th>Reference</th>
              <th>Amount</th>
              <th>Unapplied</th>
              <th>Confidence / Status</th>
              <th>Allocations &amp; Action</th>
            </tr>
          </thead>
          <tbody>
            {isLoading ? (
              <tr>
                <td colSpan={7} className="px-4 py-6 text-center text-muted-foreground">
                  Loading payments...
                </td>
              </tr>
            ) : pagedPayments.items.length === 0 ? (
              <tr>
                <td colSpan={7} className="px-4 py-6 text-center text-muted-foreground">
                  No payments matched your filter.
                </td>
              </tr>
            ) : (
              pagedPayments.items.map((pay) => (
                <tr key={pay.id} className="border-b border-border last:border-none hover:bg-muted/30">
                  <td className="px-4 py-2.5">
                    <div className="text-xs font-semibold">{pay.busy_receipt_key}</div>
                    <div className="text-[11px] text-muted-foreground">
                      {formatShortDate(pay.payment_date)}
                    </div>
                  </td>
                  <td className="px-4 py-2.5 text-xs">
                    <div className="font-medium">{pay.party_name || "Unknown Party"}</div>
                    <div className="text-muted-foreground">{pay.party_code || "—"}</div>
                  </td>
                  <td className="px-4 py-2.5 text-xs">{pay.reference || "—"}</td>
                  <td className="px-4 py-2.5 tabular-nums text-xs">
                    {formatNpr(pay.amount)}
                  </td>
                  <td className="px-4 py-2.5 tabular-nums text-xs font-semibold">
                    {formatNpr(pay.unallocated_amount)}
                  </td>
                  <td className="px-4 py-2.5 text-xs space-y-1">
                    <div className="flex flex-wrap gap-1">
                      <span className="rounded-full bg-muted px-2.5 py-0.5 font-medium">
                        {formatStatus(pay.status)}
                      </span>
                      {pay.confidence_level && (
                        <span className="rounded-full bg-primary/15 px-2 py-0.5 text-primary capitalize">
                          {pay.confidence_level} match
                        </span>
                      )}
                      {pay.is_advance && (
                        <span className="rounded-full bg-amber-500/15 px-2 py-0.5 text-amber-600 dark:text-amber-400">
                          Advance Deposit
                        </span>
                      )}
                    </div>
                    {pay.reconciliation_notes && (
                      <div className="text-[11px] text-muted-foreground max-w-xs">
                        {pay.reconciliation_notes}
                      </div>
                    )}
                  </td>
                  <td className="px-4 py-2.5 text-xs space-y-1">
                    {pay.allocations.map((a) => (
                      <div key={a.id} className="flex items-center gap-2">
                        <span className="font-mono">
                          {a.invoice_number}: {a.allocated_amount} ({a.status})
                        </span>
                        {canReconcile && a.status === "active" && (
                          <button
                            type="button"
                            onClick={() => reverseMutation.mutate(a.id)}
                            className="text-destructive hover:underline"
                          >
                            Reverse
                          </button>
                        )}
                      </div>
                    ))}
                    {canReconcile && Number(pay.unallocated_amount) > 0 && (
                      <button
                        type="button"
                        onClick={() => setAllocPaymentId(pay.id)}
                        className="rounded border border-border px-2 py-1 hover:bg-muted"
                      >
                        Allocate
                      </button>
                    )}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
        </div>
        <DataTablePagination
          page={pagedPayments.currentPage}
          totalPages={pagedPayments.totalPages}
          total={pagedPayments.total}
          pageSize={payPageSize}
          onPageChange={setPayPage}
          onPageSizeChange={(n) => {
            setPayPageSize(n);
            setPayPage(1);
          }}
          itemLabel="receipts"
        />
      </section>

      <section className="khata-sheet overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
          <div className="text-sm font-semibold">
            Credit Notes &amp; Adjustments ({filteredAdjustments.length})
          </div>
          <TableSearchInput
            value={adjSearch}
            onChange={(v) => {
              setAdjSearch(v);
              setAdjPage(1);
            }}
            placeholder="Search credit note ref, party, invoice..."
            ariaLabel="Search adjustments"
          />
        </div>
        <div className="khata-table-viewport">
        <table className="khata-table khata-table-compact">
          <thead>
            <tr>
              <th>Ref</th>
              <th>Party</th>
              <th>Type</th>
              <th>Amount</th>
              <th>Linked Invoice</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {pagedAdjustments.items.length === 0 ? (
              <tr>
                <td colSpan={6} className="px-4 py-6 text-center text-xs text-muted-foreground">
                  No adjustments matched your filter.
                </td>
              </tr>
            ) : pagedAdjustments.items.map((adj) => (
              <tr key={adj.id} className="border-b border-border last:border-none">
                <td className="px-4 py-2 font-mono text-xs">{adj.source_reference}</td>
                <td className="px-4 py-2 text-xs">
                  {adj.party_name} ({adj.party_code})
                </td>
                <td className="px-4 py-2 text-xs">{adj.adjustment_type}</td>
                <td className="px-4 py-2 font-mono text-xs">{adj.amount}</td>
                <td className="px-4 py-2 text-xs">
                  {adj.invoice_number ?? (
                    canReconcile ? (
                      linkAdjId === adj.id ? (
                        <div className="flex gap-2">
                          <select
                            value={linkInvId}
                            onChange={(e) => setLinkInvId(e.target.value)}
                            className="rounded border border-border bg-background px-2 py-1 text-xs"
                          >
                            <option value="">Select invoice...</option>
                            {openInvoices
                              .filter((i) => i.party_id === adj.party_id)
                              .map((i) => (
                                <option key={i.id} value={i.id}>
                                  {i.invoice_number} (Out: {i.outstanding_amount})
                                </option>
                              ))}
                          </select>
                          <button
                            type="button"
                            disabled={!linkInvId}
                            onClick={() => linkAdjMutation.mutate()}
                            className="rounded bg-primary px-2 py-1 text-primary-foreground"
                          >
                            Link
                          </button>
                        </div>
                      ) : (
                        <button
                          type="button"
                          onClick={() => setLinkAdjId(adj.id)}
                          className="rounded border border-border px-2 py-1 hover:bg-muted"
                        >
                          Link Invoice
                        </button>
                      )
                    ) : (
                      "Unlinked"
                    )
                  )}
                </td>
                <td className="px-4 py-2 text-xs font-medium">{adj.status}</td>
              </tr>
            ))}
          </tbody>
        </table>
        </div>
        <DataTablePagination
          page={pagedAdjustments.currentPage}
          totalPages={pagedAdjustments.totalPages}
          total={pagedAdjustments.total}
          pageSize={adjPageSize}
          onPageChange={setAdjPage}
          onPageSizeChange={(n) => {
            setAdjPageSize(n);
            setAdjPage(1);
          }}
          itemLabel="adjustments"
        />
      </section>
    </div>
  );
}