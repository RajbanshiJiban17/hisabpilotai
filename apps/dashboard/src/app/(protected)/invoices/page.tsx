"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowUpDown, Download, RotateCcw, Search, ShieldAlert } from "lucide-react";

import {
  ApiError,
  apiFetch,
  type AuthStatus,
  type PagedInvoicesRecord,
} from "@/lib/api";
import { formatAgingBucket, formatNpr, formatShortDate, formatStatus } from "@/lib/format";
import {
  DataTablePagination,
  ErrorState,
  NoticeBar,
  PageHeader,
  StatCell,
  StatusPill,
  TableSkeleton,
} from "@/components/ui/WorkspacePrimitives";

type InvoiceSortField =
  | "due_date"
  | "invoice_date"
  | "invoice_amount"
  | "outstanding_amount"
  | "invoice_number"
  | "status";

export default function InvoicesPage() {
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [bucketFilter, setBucketFilter] = useState("");
  const [disputedOnly, setDisputedOnly] = useState(false);
  const [missingDueOnly, setMissingDueOnly] = useState(false);
  const [sortBy, setSortBy] = useState<InvoiceSortField>("due_date");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("asc");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [disputeReason, setDisputeReason] = useState("Customer balance/quality claim under review");
  const [feedback, setFeedback] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    const sp = new URLSearchParams(window.location.search);
    const param = sp.get("aging_bucket");
    const qParam = sp.get("q");
    if (param) setBucketFilter(param);
    if (qParam) setSearch(qParam);
  }, []);

  const { data: auth } = useQuery<AuthStatus>({
    queryKey: ["auth", "me"],
    queryFn: () => apiFetch<AuthStatus>("/auth/me"),
  });
  const canDispute = Boolean(
    auth && ["owner_admin", "accounts_manager"].includes(auth.user.role),
  );

  const params = new URLSearchParams({
    page: String(page),
    page_size: String(pageSize),
    sort_by: sortBy,
    sort_dir: sortDir,
  });
  if (search.trim()) params.set("q", search.trim());
  if (statusFilter) params.set("status", statusFilter);
  if (bucketFilter) params.set("aging_bucket", bucketFilter);
  if (disputedOnly) params.set("is_disputed", "true");
  if (missingDueOnly) params.set("due_date_missing", "true");
  const qs = params.toString();

  const invoicesQuery = useQuery<PagedInvoicesRecord, ApiError>({
    queryKey: [
      "invoices",
      "paged",
      search,
      statusFilter,
      bucketFilter,
      disputedOnly,
      missingDueOnly,
      sortBy,
      sortDir,
      page,
      pageSize,
    ],
    queryFn: () => apiFetch<PagedInvoicesRecord>(`/invoices/paged?${qs}`),
  });

  const disputeMutation = useMutation({
    mutationFn: ({ id, is_disputed }: { id: number; is_disputed: boolean }) =>
      apiFetch(`/invoices/${id}/dispute`, {
        method: "POST",
        body: JSON.stringify({
          is_disputed,
          reason: is_disputed ? disputeReason : "Dispute resolved by authorized operator",
        }),
      }),
    onSuccess: () => {
      setErrorMsg(null);
      setFeedback("Invoice dispute state updated.");
      void queryClient.invalidateQueries({ queryKey: ["invoices"] });
      void queryClient.invalidateQueries({ queryKey: ["exceptions"] });
      void queryClient.invalidateQueries({ queryKey: ["reports"] });
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const toggleSort = (field: InvoiceSortField) => {
    if (sortBy === field) {
      setSortDir((prev) => (prev === "asc" ? "desc" : "asc"));
    } else {
      setSortBy(field);
      setSortDir(field === "due_date" ? "asc" : "desc");
    }
    setPage(1);
  };

  const exportParams = new URLSearchParams();
  if (search.trim()) exportParams.set("q", search.trim());
  if (statusFilter) exportParams.set("status", statusFilter);
  if (bucketFilter) exportParams.set("aging_bucket", bucketFilter);
  if (disputedOnly) exportParams.set("is_disputed", "true");
  if (missingDueOnly) exportParams.set("due_date_missing", "true");

  const data = invoicesQuery.data;
  const invoices = data?.items ?? [];

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Sales Ledger & Ageing"
        title="Invoices & Receivables Ledger"
        subtitle="Server-paginated, sortable bills computed as invoice amount − active allocations − linked credits."
        actions={
          <a
            href={`/api/v1/invoices/export?${exportParams.toString()}`}
            className="khata-btn-outline"
          >
            <Download className="h-3.5 w-3.5 text-primary" />
            Export CSV
          </a>
        }
      />

      {data ? (
        <section className="khata-strip grid-cols-1 sm:grid-cols-3">
          <StatCell label="Matching Invoices" value={data.total.toLocaleString("en-IN")} />
          <StatCell
            label="Open / Partial Bills"
            value={data.summary.open_count.toLocaleString("en-IN")}
            tone="primary"
          />
          <StatCell
            label="Filtered Outstanding"
            value={formatNpr(data.summary.total_outstanding_npr)}
            subtext={
              data.summary.disputed_count > 0
                ? `${data.summary.disputed_count} disputed hold(s)`
                : "No disputed holds in filter"
            }
            tone={data.summary.disputed_count > 0 ? "warning" : "success"}
          />
        </section>
      ) : (
        <section className="khata-strip grid-cols-1 sm:grid-cols-3" aria-hidden="true">
          <div className="h-[88px] animate-pulse bg-surface-subtle/50 p-4" />
          <div className="h-[88px] animate-pulse bg-surface-subtle/50 p-4" />
          <div className="h-[88px] animate-pulse bg-surface-subtle/50 p-4" />
        </section>
      )}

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
            aria-label="Search invoices"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPage(1);
            }}
            placeholder="Search invoice no., voucher key, or party..."
            className="khata-input w-full pl-9"
          />
        </div>
        <select
          aria-label="Filter invoice status"
          value={statusFilter}
          onChange={(e) => {
            setStatusFilter(e.target.value);
            setPage(1);
          }}
          className="khata-input text-xs"
        >
          <option value="">All statuses</option>
          <option value="open">Open</option>
          <option value="partial">Partial</option>
          <option value="paid">Paid</option>
          <option value="disputed">Disputed</option>
        </select>
        <select
          aria-label="Filter aging bucket"
          value={bucketFilter}
          onChange={(e) => {
            setBucketFilter(e.target.value);
            setPage(1);
          }}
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
        <label className="inline-flex items-center gap-1.5 text-xs font-medium">
          <input
            type="checkbox"
            checked={disputedOnly}
            onChange={(e) => {
              setDisputedOnly(e.target.checked);
              setPage(1);
            }}
          />
          Disputed only
        </label>
        <label className="inline-flex items-center gap-1.5 text-xs font-medium">
          <input
            type="checkbox"
            checked={missingDueOnly}
            onChange={(e) => {
              setMissingDueOnly(e.target.checked);
              setPage(1);
            }}
          />
          Missing due date
        </label>
        {canDispute && (
          <input
            type="text"
            aria-label="Dispute reason"
            value={disputeReason}
            onChange={(e) => setDisputeReason(e.target.value)}
            placeholder="Dispute reason"
            className="khata-input w-56 text-xs"
          />
        )}
        {(search || statusFilter || bucketFilter || disputedOnly || missingDueOnly) && (
          <button
            type="button"
            onClick={() => {
              setSearch("");
              setStatusFilter("");
              setBucketFilter("");
              setDisputedOnly(false);
              setMissingDueOnly(false);
              setPage(1);
            }}
            className="khata-btn-outline text-xs"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            Clear filters
          </button>
        )}
      </div>

      {invoicesQuery.error ? (
        <ErrorState
          message={invoicesQuery.error.message}
          onRetry={() => void invoicesQuery.refetch()}
        />
      ) : (
        <section className="khata-sheet overflow-hidden">
          <div className="khata-table-viewport">
          <table className="khata-table khata-table-compact">
            <thead>
              <tr>
                <th>
                  <button
                    type="button"
                    onClick={() => toggleSort("invoice_number")}
                    className="inline-flex items-center gap-1 uppercase"
                  >
                    Invoice <ArrowUpDown className="h-3 w-3" />
                  </button>
                </th>
                <th>Party</th>
                <th>
                  <button
                    type="button"
                    onClick={() => toggleSort("due_date")}
                    className="inline-flex items-center gap-1 uppercase"
                  >
                    Due / Aging <ArrowUpDown className="h-3 w-3" />
                  </button>
                </th>
                <th className="text-right">
                  <button
                    type="button"
                    onClick={() => toggleSort("invoice_amount")}
                    className="inline-flex items-center gap-1 uppercase"
                  >
                    Bill (NPR) <ArrowUpDown className="h-3 w-3" />
                  </button>
                </th>
                <th className="text-right">Allocated</th>
                <th className="text-right">Adj Net</th>
                <th className="text-right">
                  <button
                    type="button"
                    onClick={() => toggleSort("outstanding_amount")}
                    className="inline-flex items-center gap-1 uppercase"
                  >
                    Outstanding <ArrowUpDown className="h-3 w-3" />
                  </button>
                </th>
                <th>Status</th>
                {canDispute && <th className="text-right">Action</th>}
              </tr>
            </thead>
            <tbody>
              {invoicesQuery.isLoading ? (
                <TableSkeleton rows={15} cols={canDispute ? 9 : 8} />
              ) : invoices.length === 0 ? (
                <tr>
                  <td
                    colSpan={canDispute ? 9 : 8}
                    className="py-8 text-center text-xs text-muted-foreground"
                  >
                    No invoices matched your filters.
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
                      <Link
                        href={`/parties?party_id=${inv.party_id}`}
                        className="font-medium text-foreground hover:text-primary hover:underline"
                      >
                        {inv.party_name}
                      </Link>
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
          </div>

          {data && (
            <DataTablePagination
              page={data.page}
              totalPages={data.total_pages}
              total={data.total}
              pageSize={pageSize}
              onPageChange={setPage}
              onPageSizeChange={(n) => {
                setPageSize(n);
                setPage(1);
              }}
            />
          )}
        </section>
      )}
    </div>
  );
}
