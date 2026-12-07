"use client";

import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Phone, Search, ShieldBan, UserPlus, Users } from "lucide-react";

import {
  ApiError,
  apiFetch,
  type AuthStatus,
  type PartyDetailRecord,
  type PartyMergeReviewRecord,
  type PartySummaryRecord,
} from "@/lib/api";
import { formatNpr, formatStatus } from "@/lib/format";
import {
  EmptyState,
  NoticeBar,
  PageHeader,
  StatusPill,
} from "@/components/ui/WorkspacePrimitives";

export default function PartiesPage() {
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [selectedPartyId, setSelectedPartyId] = useState<number | null>(null);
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

  const queryStr = new URLSearchParams();
  if (search.trim()) queryStr.set("q", search.trim());
  if (statusFilter) queryStr.set("status", statusFilter);
  const qs = queryStr.toString();

  const { data: parties = [], isLoading } = useQuery<PartySummaryRecord[], ApiError>({
    queryKey: ["parties", search, statusFilter],
    queryFn: () => apiFetch<PartySummaryRecord[]>(`/parties${qs ? `?${qs}` : ""}`),
  });

  const { data: mergeReviews = [] } = useQuery<PartyMergeReviewRecord[], ApiError>({
    queryKey: ["parties", "merge-reviews"],
    queryFn: () => apiFetch<PartyMergeReviewRecord[]>("/parties/merge-reviews?status=pending"),
  });

  const { data: detail } = useQuery<PartyDetailRecord, ApiError>({
    queryKey: ["parties", "detail", selectedPartyId],
    queryFn: () => apiFetch<PartyDetailRecord>(`/parties/${selectedPartyId}`),
    enabled: selectedPartyId !== null,
  });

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

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Customer Directory & Consent"
        title="Parties & Contact Registry"
        subtitle="Separated contacts, consent/DNC flags, duplicate-name merge review, and live NPR party balances."
        actions={
          canWriteNotes && (
            <button
              type="button"
              onClick={() => scanMergeMutation.mutate()}
              disabled={scanMergeMutation.isPending}
              className="khata-btn-outline"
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

      {mergeReviews.length > 0 && (
        <section className="khata-sheet border-l-4 border-l-amber-500 p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wide text-amber-700 dark:text-amber-300">
              <AlertTriangle className="h-4 w-4" />
              Pending Similar-Name Merge Reviews ({mergeReviews.length}) — Never Auto-Merged
            </div>
            {canWriteContacts && (
              <input
                type="text"
                value={mergeReason}
                onChange={(e) => setMergeReason(e.target.value)}
                placeholder="Resolution reason..."
                className="khata-input w-64 text-xs"
              />
            )}
          </div>
          <div className="space-y-2">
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

      <div className="khata-sheet flex flex-wrap gap-3 p-3.5">
        <div className="relative min-w-[220px] flex-1">
          <Search className="absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search by party name or BUSY code..."
            className="khata-input w-full pl-9"
          />
        </div>
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="khata-input text-xs"
        >
          <option value="">All statuses</option>
          <option value="active">Active</option>
          <option value="inactive">Inactive</option>
          <option value="blocked">Blocked</option>
        </select>
      </div>

      <div className="grid items-start gap-5 lg:grid-cols-12">
        <section className="khata-sheet overflow-x-auto lg:col-span-7">
          <table className="khata-table">
            <thead>
              <tr>
                <th>Code</th>
                <th>Party Name</th>
                <th>Primary Contact</th>
                <th className="text-right">Bills</th>
                <th className="text-right">Outstanding</th>
                <th>Flags</th>
              </tr>
            </thead>
            <tbody>
              {isLoading ? (
                <tr>
                  <td colSpan={6} className="py-8 text-center text-xs text-muted-foreground">
                    Loading parties...
                  </td>
                </tr>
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
                    onClick={() => {
                      setSelectedPartyId(party.id);
                      setNoteInput(party.account_notes ?? "");
                    }}
                    className={`cursor-pointer ${
                      selectedPartyId === party.id ? "bg-primary/5" : ""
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
        </section>

        <aside className="khata-sheet border-t-2 border-t-primary p-5 space-y-4 lg:col-span-5 lg:sticky lg:top-6">
          {!detail ? (
            <EmptyState
              icon={<Users className="h-5 w-5" />}
              title="Select a customer account"
              description="Click any party row on the left to inspect verified contacts, opt-out / DNC suppression controls, notes, and recent bills."
            />
          ) : (
            <>
              <div className="space-y-3 border-b border-border pb-4">
                <div>
                  <h2 className="text-base font-bold tracking-tight">
                    {detail.party.display_name}{" "}
                    <span className="font-mono text-xs font-normal text-muted-foreground">
                      ({detail.party.busy_party_code})
                    </span>
                  </h2>
                  <p className="mt-0.5 font-mono text-xs text-muted-foreground">
                    Credit Limit: NPR {detail.party.credit_limit} • Outstanding: NPR{" "}
                    {detail.party.total_outstanding}
                  </p>
                </div>
                {canWriteContacts && (
                  <div className="flex flex-wrap items-center gap-2">
                    <input
                      value={dncReason}
                      onChange={(e) => setDncReason(e.target.value)}
                      placeholder="DNC / opt-out reason"
                      className="khata-input flex-1 min-w-[140px] py-1 text-xs"
                    />
                    <input
                      type="date"
                      value={dncReviewDate}
                      onChange={(e) => setDncReviewDate(e.target.value)}
                      title="Review date"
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
              </div>

              <div className="space-y-4">
            <div className="space-y-3 rounded-md border border-border bg-surface-subtle/40 p-4">
              <h3 className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wide text-muted-foreground">
                <Phone className="h-3.5 w-3.5 text-primary" />
                Contacts ({detail.contacts.length})
              </h3>
              <div className="space-y-2 text-xs">
                {detail.contacts.map((c) => (
                  <div
                    key={c.id}
                    className="flex items-center justify-between rounded-md border border-border bg-card px-3 py-2"
                  >
                    <div>
                      <div className="font-semibold">
                        {c.contact_name || "Primary Contact"}{" "}
                        {c.is_primary && (
                          <span className="ml-1 rounded bg-primary/10 px-1.5 py-0.5 text-[10px] font-semibold text-primary">
                            Primary
                          </span>
                        )}
                      </div>
                      <div className="font-mono text-[11px] text-muted-foreground">
                        {c.phone_e164 || "No phone"} • {c.email || "No email"}
                      </div>
                    </div>
                    <div className="flex items-center gap-3 text-right">
                      <div>
                        <div className="font-medium capitalize">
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
                      value={channel}
                      onChange={(e) => setChannel(e.target.value)}
                      className="khata-input flex-1 py-1 text-xs"
                    >
                      <option value="whatsapp">WhatsApp</option>
                      <option value="sms">SMS</option>
                      <option value="email">Email</option>
                    </select>
                    <select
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

            <div className="space-y-3 rounded-md border border-border bg-surface-subtle/40 p-4">
              <h3 className="text-xs font-bold uppercase tracking-wide text-muted-foreground">
                Account Notes &amp; Recent Invoices
              </h3>
              {canWriteNotes && (
                <div className="space-y-2">
                  <textarea
                    rows={2}
                    value={noteInput}
                    onChange={(e) => setNoteInput(e.target.value)}
                    placeholder="Account notes..."
                    className="khata-input w-full text-xs"
                  />
                  <button
                    type="button"
                    onClick={() => saveNotesMutation.mutate()}
                    className="khata-btn-outline"
                  >
                    Save Notes
                  </button>
                </div>
              )}
              <div className="max-h-52 divide-y divide-border overflow-y-auto rounded-md border border-border bg-card">
                {detail.invoices.map((inv) => (
                  <div
                    key={inv.id}
                    className="flex items-center justify-between px-3 py-2 text-xs"
                  >
                    <div>
                      <span className="font-mono font-semibold">{inv.invoice_number}</span>
                      <span className="ml-2 text-muted-foreground">
                        {inv.due_date ?? "No due date"}
                      </span>
                    </div>
                    <div className="flex items-center gap-2">
                      <span className="ledger-nums font-mono font-semibold">
                        NPR {inv.outstanding_amount}
                      </span>
                      <StatusPill
                        label={inv.status}
                        tone={inv.status === "paid" ? "success" : "neutral"}
                      />
                    </div>
                  </div>
                ))}
              </div>
            </div>
              </div>
            </>
          )}
        </aside>
      </div>
    </div>
  );
}
