"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, ArrowUpRight, Phone, Search, ShieldBan, UserPlus, Users } from "lucide-react";

import {
  ApiError,
  apiFetch,
  type AuthStatus,
  type PagedPartiesRecord,
  type PartyDetailRecord,
  type PartyMergeReviewRecord,
} from "@/lib/api";
import {
  formatChannel,
  formatDateTime,
  formatNpr,
  formatShortDate,
  formatStage,
  formatStatus,
} from "@/lib/format";
import {
  DataTablePagination,
  EmptyState,
  ErrorState,
  NoticeBar,
  PageHeader,
  StatusPill,
  TableSkeleton,
} from "@/components/ui/WorkspacePrimitives";

type DossierTab = "ledger" | "invoices" | "contacts" | "reminders" | "notes";
type PartySortField = "outstanding" | "name" | "code" | "open_invoices";

export default function PartiesPage() {
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [sortBy, setSortBy] = useState<PartySortField>("outstanding");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [selectedPartyId, setSelectedPartyId] = useState<number | null>(null);
  const [dossierTab, setDossierTab] = useState<DossierTab>("ledger");
  const [contactName, setContactName] = useState("");
  const [phone, setPhone] = useState("");
  const [email, setEmail] = useState("");
  const [channel, setChannel] = useState("whatsapp");
  const [language, setLanguage] = useState("en");
  const [noteInput, setNoteInput] = useState("");
  const [mergeReason, setMergeReason] = useState("Verified duplicate customer in BUSY");
  const [dncReason, setDncReason] = useState("Operator placed Do-Not-Contact hold");
  const [dncReviewDate, setDncReviewDate] = useState("");
  const [feedback, setFeedback] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    const pid = new URLSearchParams(window.location.search).get("party_id");
    if (pid && /^\d+$/.test(pid)) {
      setSelectedPartyId(Number(pid));
    }
  }, []);

  const { data: auth } = useQuery<AuthStatus>({
    queryKey: ["auth", "me"],
    queryFn: () => apiFetch<AuthStatus>("/auth/me"),
  });

  const canWriteContacts = Boolean(
    auth && ["owner_admin", "accounts_manager"].includes(auth.user.role),
  );
  const canWriteNotes = Boolean(
    auth && ["owner_admin", "accounts_manager", "accounts_staff"].includes(auth.user.role),
  );

  const queryStr = new URLSearchParams({
    page: String(page),
    page_size: String(pageSize),
    sort_by: sortBy,
    sort_dir: sortDir,
  });
  if (search.trim()) queryStr.set("q", search.trim());
  if (statusFilter) queryStr.set("status", statusFilter);

  const partiesQuery = useQuery<PagedPartiesRecord, ApiError>({
    queryKey: ["parties", "paged", search, statusFilter, sortBy, sortDir, page, pageSize],
    queryFn: () => apiFetch<PagedPartiesRecord>(`/parties/paged?${queryStr.toString()}`),
  });

  const { data: mergeReviews = [] } = useQuery<PartyMergeReviewRecord[], ApiError>({
    queryKey: ["parties", "merge-reviews"],
    queryFn: () => apiFetch<PartyMergeReviewRecord[]>("/parties/merge-reviews?status=pending"),
  });

  const detailQuery = useQuery<PartyDetailRecord, ApiError>({
    queryKey: ["parties", "detail", selectedPartyId],
    queryFn: () => apiFetch<PartyDetailRecord>(`/parties/${selectedPartyId}`),
    enabled: selectedPartyId !== null,
  });

  useEffect(() => {
    if (detailQuery.data?.party.account_notes !== undefined) {
      setNoteInput(detailQuery.data.party.account_notes ?? "");
    }
  }, [detailQuery.data?.party.id, detailQuery.data?.party.account_notes]);

  const scanMergeMutation = useMutation({
    mutationFn: () =>
      apiFetch<PartyMergeReviewRecord[]>("/parties/merge-reviews/scan", { method: "POST" }),
    onSuccess: () => {
      setErrorMsg(null);
      setFeedback("Similar party scan complete.");
      void queryClient.invalidateQueries({ queryKey: ["parties"] });
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const decideMergeMutation = useMutation({
    mutationFn: ({ id, action }: { id: number; action: "merge" | "dismiss" }) =>
      apiFetch<PartyMergeReviewRecord>(`/parties/merge-reviews/${id}/decide`, {
        method: "POST",
        body: JSON.stringify({ action, resolution_reason: mergeReason || "Reviewed" }),
      }),
    onSuccess: (res) => {
      setErrorMsg(null);
      setFeedback(`Merge review #${res.id} marked ${res.status}.`);
      void queryClient.invalidateQueries({ queryKey: ["parties"] });
      void queryClient.invalidateQueries({ queryKey: ["exceptions"] });
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const addContactMutation = useMutation({
    mutationFn: () =>
      apiFetch(`/parties/${selectedPartyId}/contacts`, {
        method: "POST",
        body: JSON.stringify({
          contact_name: contactName || null,
          phone: phone || null,
          email: email || null,
          preferred_channel: channel,
          preferred_language: language,
          consent_status: "granted",
          is_primary: false,
        }),
      }),
    onSuccess: () => {
      setErrorMsg(null);
      setContactName("");
      setPhone("");
      setEmail("");
      setFeedback("Contact added.");
      void queryClient.invalidateQueries({ queryKey: ["parties"] });
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const saveNotesMutation = useMutation({
    mutationFn: () =>
      apiFetch(`/parties/${selectedPartyId}`, {
        method: "PATCH",
        body: JSON.stringify({ account_notes: noteInput }),
      }),
    onSuccess: () => {
      setErrorMsg(null);
      setFeedback("Account notes updated.");
      void queryClient.invalidateQueries({ queryKey: ["parties"] });
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const toggleDncMutation = useMutation({
    mutationFn: (active: boolean) =>
      apiFetch(`/parties/${selectedPartyId}/dnc`, {
        method: "POST",
        body: JSON.stringify({
          active,
          channel: "all",
          reason: active
            ? dncReason.trim() || "Operator placed Do-Not-Contact hold"
            : "Authorized DNC clearance",
          review_date: active && dncReviewDate ? dncReviewDate : null,
        }),
      }),
    onSuccess: () => {
      setErrorMsg(null);
      setFeedback("Do-Not-Contact status updated.");
      void queryClient.invalidateQueries({ queryKey: ["parties"] });
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const toggleContactSuppressionMutation = useMutation({
    mutationFn: ({
      contactId,
      optedOut,
    }: {
      contactId: number;
      optedOut: boolean;
    }) =>
      apiFetch(`/parties/${selectedPartyId}/contacts/${contactId}/suppression`, {
        method: "PATCH",
        body: JSON.stringify({
          opted_out: optedOut,
          consent_status: optedOut ? "revoked" : "granted",
          reason: optedOut ? "Customer opt-out recorded" : "Authorized contact re-enabled",
          review_date: optedOut && dncReviewDate ? dncReviewDate : null,
        }),
      }),
    onSuccess: () => {
      setErrorMsg(null);
      setFeedback("Contact suppression status updated.");
      void queryClient.invalidateQueries({ queryKey: ["parties"] });
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const parties = partiesQuery.data?.items ?? [];
  const detail = detailQuery.data;

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Customer Directory & Drill-Down"
        title="Parties & Contact Registry"
        subtitle="Server-paginated party ledger, contacts, opt-out/DNC controls, reminder history, and duplicate checks."
        actions={
          canWriteNotes && (
            <button
              type="button"
              onClick={() => scanMergeMutation.mutate()}
              disabled={scanMergeMutation.isPending}
              className="khata-btn-outline whitespace-nowrap"
            >
              Scan Similar Names
            </button>
          )
        }
      />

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
            aria-label="Search parties"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPage(1);
            }}
            placeholder="Search by party name or BUSY code..."
            className="khata-input w-full pl-9"
          />
        </div>
        <select
          aria-label="Filter party status"
          value={statusFilter}
          onChange={(e) => {
            setStatusFilter(e.target.value);
            setPage(1);
          }}
          className="khata-input text-xs"
        >
          <option value="">All statuses</option>
          <option value="active">Active</option>
          <option value="inactive">Inactive</option>
          <option value="blocked">Blocked</option>
        </select>
        <select
          aria-label="Sort parties by"
          value={sortBy}
          onChange={(e) => {
            setSortBy(e.target.value as PartySortField);
            setPage(1);
          }}
          className="khata-input text-xs"
        >
          <option value="outstanding">Sort: Outstanding</option>
          <option value="open_invoices">Sort: Open Bills</option>
          <option value="name">Sort: Party Name</option>
          <option value="code">Sort: BUSY Code</option>
        </select>
        <button
          type="button"
          onClick={() => {
            setSortDir((prev) => (prev === "asc" ? "desc" : "asc"));
            setPage(1);
          }}
          className="khata-btn-outline text-xs"
        >
          {sortDir === "desc" ? "Desc ↓" : "Asc ↑"}
        </button>
      </div>

      {partiesQuery.error ? (
        <ErrorState
          message={partiesQuery.error.message}
          onRetry={() => void partiesQuery.refetch()}
        />
      ) : (
        <div className="grid items-start gap-5 lg:grid-cols-12">
          <section className="khata-sheet overflow-hidden lg:col-span-7">
            <div className="khata-table-viewport">
            <table className="khata-table khata-table-compact">
              <thead>
                <tr>
                  <th className="whitespace-nowrap">Code</th>
                  <th className="whitespace-nowrap">Party Name</th>
                  <th className="whitespace-nowrap">Contact</th>
                  <th className="whitespace-nowrap text-right">Bills</th>
                  <th className="whitespace-nowrap text-right">Outstanding</th>
                  <th className="whitespace-nowrap">Flags</th>
                </tr>
              </thead>
              <tbody>
                {partiesQuery.isLoading ? (
                  <TableSkeleton rows={12} cols={6} />
                ) : parties.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="py-8 text-center text-xs text-muted-foreground">
                      No parties matched your filter.
                    </td>
                  </tr>
                ) : (
                  parties.map((party) => (
                    <tr
                      key={party.id}
                      tabIndex={0}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          setSelectedPartyId(party.id);
                        }
                      }}
                      onClick={() => setSelectedPartyId(party.id)}
                      className={`cursor-pointer ${
                        selectedPartyId === party.id
                          ? "bg-primary/[0.07] shadow-[inset_3px_0_0_hsl(var(--primary))]"
                          : ""
                      }`}
                    >
                      <td className="font-mono text-xs font-medium text-muted-foreground">
                        {party.busy_party_code}
                      </td>
                      <td>
                        <div className="font-semibold text-foreground">{party.display_name}</div>
                        <div className="font-mono text-[11px] text-emerald-700 dark:text-emerald-400">
                          Adv: {formatNpr(party.unapplied_credit)}
                        </div>
                      </td>
                      <td className="text-xs text-muted-foreground">
                        {party.primary_phone || party.primary_email || "Missing contact"}
                      </td>
                      <td className="ledger-nums text-right font-mono text-xs">
                        {party.open_invoice_count}
                      </td>
                      <td className="ledger-nums text-right font-mono font-bold text-primary">
                        {formatNpr(party.total_outstanding)}
                      </td>
                      <td className="space-x-1">
                        <StatusPill
                          label={formatStatus(party.status)}
                          tone={party.status === "active" ? "success" : "neutral"}
                        />
                        {(party.opted_out || party.dnc_active) && (
                          <StatusPill label="DNC" tone="danger" />
                        )}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
            </div>
            {partiesQuery.data && (
              <DataTablePagination
                page={partiesQuery.data.page}
                totalPages={partiesQuery.data.total_pages}
                total={partiesQuery.data.total}
                pageSize={pageSize}
                onPageChange={setPage}
                onPageSizeChange={(n) => {
                  setPageSize(n);
                  setPage(1);
                }}
              />
            )}
          </section>

          <aside className="khata-sheet border-t-2 border-t-primary p-5 space-y-4 lg:col-span-5 lg:sticky lg:top-6">
            {selectedPartyId === null ? (
              <EmptyState
                icon={<Users className="h-5 w-5" />}
                title="Select a customer account"
                description="Click any party row on the left to inspect ledger totals, invoices, contacts, reminder history, and notes."
              />
            ) : detailQuery.isLoading ? (
              <div className="py-10 text-center text-xs text-muted-foreground">
                Loading party dossier...
              </div>
            ) : detailQuery.error || !detail ? (
              <ErrorState
                message={detailQuery.error?.message || "Unable to load party dossier."}
                onRetry={() => void detailQuery.refetch()}
              />
            ) : (
              <>
                <div className="space-y-2 border-b border-border pb-3">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <h2 className="text-base font-bold tracking-tight">
                        {detail.party.display_name}
                      </h2>
                      <div className="font-mono text-xs text-muted-foreground">
                        {detail.party.busy_party_code} • Credit Limit:{" "}
                        {formatNpr(detail.party.credit_limit)}
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <Link
                        href={`/invoices?aging_bucket=&q=${encodeURIComponent(detail.party.busy_party_code)}`}
                        className="khata-btn-outline px-2 py-1 text-[11px]"
                      >
                        Bills <ArrowUpRight className="h-3 w-3" />
                      </Link>
                      <StatusPill
                        label={formatStatus(detail.party.status)}
                        tone={detail.party.status === "active" ? "success" : "neutral"}
                      />
                    </div>
                  </div>

                  <div className="inline-flex flex-wrap rounded-md border border-border bg-surface-subtle p-1">
                    {(
                      [
                        ["ledger", "Ledger"],
                        ["invoices", `Bills (${detail.invoices.length})`],
                        ["contacts", `Contacts (${detail.contacts.length})`],
                        ["reminders", `Reminders (${detail.notifications?.length ?? 0})`],
                        ["notes", "Notes"],
                      ] as [DossierTab, string][]
                    ).map(([k, lbl]) => (
                      <button
                        key={k}
                        type="button"
                        onClick={() => setDossierTab(k)}
                        className={`rounded px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                          dossierTab === k
                            ? "bg-card text-foreground shadow-sm"
                            : "text-muted-foreground hover:text-foreground"
                        }`}
                      >
                        {lbl}
                      </button>
                    ))}
                  </div>
                </div>

                {dossierTab === "ledger" && (
                  <div className="space-y-3 text-xs">
                    <div className="grid grid-cols-2 gap-2.5">
                      <div className="rounded-md border border-border bg-surface-subtle/50 p-3">
                        <div className="text-[10px] font-semibold uppercase text-muted-foreground">
                          Total Billed
                        </div>
                        <div className="ledger-nums mt-1 font-mono text-sm font-bold">
                          {formatNpr(detail.ledger_totals?.gross_billed ?? "0.00")}
                        </div>
                      </div>
                      <div className="rounded-md border border-border bg-surface-subtle/50 p-3">
                        <div className="text-[10px] font-semibold uppercase text-muted-foreground">
                          Net Outstanding
                        </div>
                        <div className="ledger-nums mt-1 font-mono text-sm font-bold text-primary">
                          {formatNpr(detail.party.total_outstanding)}
                        </div>
                      </div>
                      <div className="rounded-md border border-border bg-surface-subtle/50 p-3">
                        <div className="text-[10px] font-semibold uppercase text-muted-foreground">
                          Allocated Paid
                        </div>
                        <div className="ledger-nums mt-1 font-mono text-sm font-bold text-emerald-700 dark:text-emerald-400">
                          {formatNpr(detail.ledger_totals?.total_allocated ?? "0.00")}
                        </div>
                      </div>
                      <div className="rounded-md border border-border bg-surface-subtle/50 p-3">
                        <div className="text-[10px] font-semibold uppercase text-muted-foreground">
                          Unapplied / Advance
                        </div>
                        <div className="ledger-nums mt-1 font-mono text-sm font-bold text-accent-warm">
                          {formatNpr(detail.party.unapplied_credit)}
                        </div>
                      </div>
                    </div>

                    <div className="rounded-md border border-border bg-card p-3 space-y-1.5">
                      <div className="font-semibold text-foreground">
                        Recent Receipts ({detail.payments.length})
                      </div>
                      {detail.payments.length === 0 ? (
                        <p className="text-[11px] text-muted-foreground">No receipts imported yet.</p>
                      ) : (
                        <div className="max-h-40 divide-y divide-border overflow-y-auto">
                          {detail.payments.slice(0, 10).map((pay) => (
                            <div
                              key={pay.id}
                              className="flex items-center justify-between py-1.5 text-[11px]"
                            >
                              <div>
                                <span className="font-mono font-semibold">
                                  {pay.busy_receipt_key}
                                </span>
                                <span className="ml-2 text-muted-foreground">
                                  {formatShortDate(pay.payment_date)}
                                </span>
                              </div>
                              <span className="ledger-nums font-mono font-semibold text-emerald-700 dark:text-emerald-400">
                                {formatNpr(pay.amount)}
                              </span>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                )}

                {dossierTab === "invoices" && (
                  <div className="max-h-80 divide-y divide-border overflow-y-auto rounded-md border border-border bg-card">
                    {detail.invoices.length === 0 ? (
                      <p className="p-4 text-xs text-muted-foreground">No bills for this party.</p>
                    ) : (
                      detail.invoices.map((inv) => (
                        <div
                          key={inv.id}
                          className="flex items-center justify-between px-3 py-2 text-xs"
                        >
                          <div>
                            <div className="font-mono font-semibold">{inv.invoice_number}</div>
                            <div className="text-[11px] text-muted-foreground">
                              Due: {formatShortDate(inv.due_date)}
                            </div>
                          </div>
                          <div className="flex items-center gap-2">
                            <span className="ledger-nums font-mono font-semibold">
                              {formatNpr(inv.outstanding_amount)}
                            </span>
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
                          </div>
                        </div>
                      ))
                    )}
                  </div>
                )}

                {dossierTab === "contacts" && (
                  <div className="space-y-3 text-xs">
                    {canWriteContacts && (
                      <div className="flex flex-wrap items-center gap-2 rounded-md border border-border bg-surface-subtle/40 p-2.5">
                        <input
                          aria-label="DNC reason"
                          value={dncReason}
                          onChange={(e) => setDncReason(e.target.value)}
                          placeholder="DNC / opt-out reason"
                          className="khata-input flex-1 min-w-[140px] py-1 text-xs"
                        />
                        <input
                          type="date"
                          aria-label="Suppression review date"
                          value={dncReviewDate}
                          onChange={(e) => setDncReviewDate(e.target.value)}
                          className="khata-input py-1 text-xs"
                        />
                        <button
                          type="button"
                          onClick={() => toggleDncMutation.mutate(!detail.party.dnc_active)}
                          className="khata-btn-outline"
                        >
                          <ShieldBan className="h-3.5 w-3.5 text-accent-warm" />
                          {detail.party.dnc_active ? "Clear DNC" : "DNC Hold"}
                        </button>
                      </div>
                    )}

                    <div className="space-y-2">
                      {detail.contacts.map((c) => (
                        <div
                          key={c.id}
                          className="flex items-center justify-between rounded-md border border-border bg-card px-3 py-2"
                        >
                          <div>
                            <div className="flex items-center gap-1.5 font-semibold">
                              <Phone className="h-3 w-3 text-primary" />
                              <span>{c.contact_name || "Primary Contact"}</span>
                              {c.is_primary && (
                                <span className="rounded bg-primary/10 px-1.5 py-0.5 text-[10px] font-semibold text-primary">
                                  Primary
                                </span>
                              )}
                            </div>
                            <div className="font-mono text-[11px] text-muted-foreground">
                              {c.phone_e164 || "No phone"} • {c.email || "No email"}
                            </div>
                          </div>
                          <div className="flex items-center gap-2 text-right">
                            <div>
                              <div className="capitalize">
                                {c.preferred_channel} ({c.preferred_language})
                              </div>
                              <div className="text-[11px] text-muted-foreground">
                                {c.opted_out ? "Opted Out" : c.consent_status}
                              </div>
                            </div>
                            {canWriteContacts && (
                              <button
                                type="button"
                                onClick={() =>
                                  toggleContactSuppressionMutation.mutate({
                                    contactId: c.id,
                                    optedOut: !c.opted_out,
                                  })
                                }
                                className="khata-btn-outline py-1 text-[11px]"
                              >
                                {c.opted_out ? "Re-enable" : "Opt Out"}
                              </button>
                            )}
                          </div>
                        </div>
                      ))}
                    </div>

                    {canWriteContacts && (
                      <div className="grid gap-2 border-t border-border pt-3 sm:grid-cols-2">
                        <input
                          value={contactName}
                          onChange={(e) => setContactName(e.target.value)}
                          placeholder="Contact name"
                          className="khata-input py-1 text-xs"
                        />
                        <input
                          value={phone}
                          onChange={(e) => setPhone(e.target.value)}
                          placeholder="Nepal mobile (+97798...)"
                          className="khata-input py-1 text-xs"
                        />
                        <input
                          value={email}
                          onChange={(e) => setEmail(e.target.value)}
                          placeholder="Email"
                          className="khata-input py-1 text-xs"
                        />
                        <div className="flex gap-2">
                          <select
                            aria-label="Preferred channel"
                            value={channel}
                            onChange={(e) => setChannel(e.target.value)}
                            className="khata-input flex-1 py-1 text-xs"
                          >
                            <option value="whatsapp">WhatsApp</option>
                            <option value="sms">SMS</option>
                            <option value="email">Email</option>
                          </select>
                          <select
                            aria-label="Preferred language"
                            value={language}
                            onChange={(e) => setLanguage(e.target.value)}
                            className="khata-input py-1 text-xs"
                          >
                            <option value="en">EN</option>
                            <option value="ne">NE</option>
                          </select>
                        </div>
                        <button
                          type="button"
                          onClick={() => addContactMutation.mutate()}
                          disabled={addContactMutation.isPending}
                          className="khata-btn-primary sm:col-span-2"
                        >
                          <UserPlus className="h-3.5 w-3.5" />
                          Add Contact
                        </button>
                      </div>
                    )}
                  </div>
                )}

                {dossierTab === "reminders" && (
                  <div className="max-h-80 space-y-2 overflow-y-auto">
                    {(detail.notifications ?? []).length === 0 ? (
                      <p className="py-6 text-center text-xs text-muted-foreground">
                        No reminder history recorded for this customer.
                      </p>
                    ) : (
                      (detail.notifications ?? []).map((n) => (
                        <div
                          key={n.id}
                          className="rounded-md border border-border bg-surface-subtle/40 p-3 text-xs space-y-1"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-semibold">
                              {formatStage(n.stage)} · {formatChannel(n.channel)} (
                              {n.language.toUpperCase()})
                            </span>
                            <StatusPill
                              label={formatStatus(n.status)}
                              tone={
                                n.status === "delivered" || n.status === "sent"
                                  ? "success"
                                  : n.status === "blocked" || n.status === "failed"
                                    ? "danger"
                                    : "neutral"
                              }
                            />
                          </div>
                          <div className="font-mono text-[11px] text-muted-foreground">
                            {n.amount_npr_snapshot ? formatNpr(n.amount_npr_snapshot) : "—"} ·{" "}
                            {formatDateTime(n.sent_at || n.created_at)}
                          </div>
                          <p className="line-clamp-2 text-[11px] text-foreground/80">
                            {n.content_snapshot}
                          </p>
                        </div>
                      ))
                    )}
                  </div>
                )}

                {dossierTab === "notes" && (
                  <div className="space-y-3 text-xs">
                    {canWriteNotes ? (
                      <>
                        <textarea
                          rows={4}
                          aria-label="Account notes"
                          value={noteInput}
                          onChange={(e) => setNoteInput(e.target.value)}
                          placeholder="Internal follow-up notes for this customer..."
                          className="khata-input w-full text-xs"
                        />
                        <button
                          type="button"
                          onClick={() => saveNotesMutation.mutate()}
                          disabled={saveNotesMutation.isPending}
                          className="khata-btn-primary"
                        >
                          Save Notes
                        </button>
                      </>
                    ) : (
                      <p className="rounded-md border border-border bg-surface-subtle/40 p-3 text-muted-foreground">
                        {detail.party.account_notes || "No account notes recorded."}
                      </p>
                    )}
                  </div>
                )}
              </>
            )}
          </aside>
        </div>
      )}

      {mergeReviews.length > 0 && (
        <section id="merge-reviews" className="khata-sheet border-l-4 border-l-amber-500 p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wide text-amber-800 dark:text-amber-300">
              <AlertTriangle className="h-4 w-4" />
              Pending Similar-Name Merge Reviews ({mergeReviews.length}) — Never Auto-Merged
            </div>
            {canWriteContacts && (
              <input
                type="text"
                aria-label="Merge resolution reason"
                value={mergeReason}
                onChange={(e) => setMergeReason(e.target.value)}
                placeholder="Resolution reason..."
                className="khata-input w-64 text-xs"
              />
            )}
          </div>
          <div className="max-h-72 space-y-2 overflow-y-auto pr-1">
            {mergeReviews.map((rev) => (
              <div
                key={rev.id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-border bg-surface-subtle/40 px-3 py-2 text-xs"
              >
                <div>
                  <span className="font-semibold">{rev.primary_party_name}</span> (
                  <span className="font-mono">{rev.primary_party_code}</span>)
                  {" ↔ "}
                  <span className="font-semibold">{rev.candidate_party_name}</span> (
                  <span className="font-mono">{rev.candidate_party_code}</span>)
                  <span className="ml-2 rounded bg-card px-1.5 py-0.5 font-mono text-[11px]">
                    sim {rev.similarity_score}
                  </span>
                </div>
                {canWriteContacts && (
                  <div className="flex gap-2">
                    <button
                      type="button"
                      onClick={() => decideMergeMutation.mutate({ id: rev.id, action: "merge" })}
                      className="khata-btn-primary py-1"
                    >
                      Approve Merge
                    </button>
                    <button
                      type="button"
                      onClick={() => decideMergeMutation.mutate({ id: rev.id, action: "dismiss" })}
                      className="khata-btn-outline py-1"
                    >
                      Keep Separate
                    </button>
                  </div>
                )}
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
