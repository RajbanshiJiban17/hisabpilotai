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
    mutationFn: () => apiFetch<PartyMergeReviewRecord[]>("/parties/merge-reviews/scan", { method: "POST" }),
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
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight flex items-center gap-2">
            <Users className="h-6 w-6 text-primary" />
            Parties & Contact Registry
          </h1>
          <p className="text-xs text-muted-foreground">
            Separated contacts, consent/DNC flags, duplicate-name merge review, and party balances.
          </p>
        </div>
        {canWriteNotes && (
          <button
            type="button"
            onClick={() => scanMergeMutation.mutate()}
            disabled={scanMergeMutation.isPending}
            className="rounded-lg border border-border bg-card px-3 py-2 text-xs font-medium hover:bg-muted"
          >
            Scan Similar Names
          </button>
        )}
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

      {mergeReviews.length > 0 && (
        <section className="rounded-xl border border-amber-500/40 bg-amber-500/5 p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-sm font-semibold text-amber-500">
              <AlertTriangle className="h-4 w-4" />
              Pending Similar-Name Merge Reviews ({mergeReviews.length}) — Never Auto-Merged
            </div>
            {canWriteContacts && (
              <input
                type="text"
                value={mergeReason}
                onChange={(e) => setMergeReason(e.target.value)}
                placeholder="Resolution reason..."
                className="rounded border border-border bg-background px-2.5 py-1 text-xs w-64"
              />
            )}
          </div>
          <div className="space-y-2">
            {mergeReviews.map((rev) => (
              <div
                key={rev.id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-card px-3 py-2 text-xs"
              >
                <div>
                  <span className="font-semibold">{rev.primary_party_name}</span> ({rev.primary_party_code})
                  {" ↔ "}
                  <span className="font-semibold">{rev.candidate_party_name}</span> ({rev.candidate_party_code})
                  <span className="ml-2 rounded bg-muted px-1.5 py-0.5 font-mono">
                    sim {rev.similarity_score}
                  </span>
                </div>
                {canWriteContacts && (
                  <div className="flex gap-2">
                    <button
                      type="button"
                      onClick={() => decideMergeMutation.mutate({ id: rev.id, action: "merge" })}
                      className="rounded bg-primary px-2.5 py-1 font-medium text-primary-foreground hover:opacity-90"
                    >
                      Approve Merge
                    </button>
                    <button
                      type="button"
                      onClick={() => decideMergeMutation.mutate({ id: rev.id, action: "dismiss" })}
                      className="rounded border border-border px-2.5 py-1 font-medium hover:bg-muted"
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

      <div className="flex flex-wrap gap-3">
        <div className="relative flex-1 min-w-[220px]">
          <Search className="absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search by party name or BUSY code..."
            className="w-full rounded-lg border border-border bg-card pl-9 pr-3 py-2 text-sm"
          />
        </div>
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded-lg border border-border bg-card px-3 py-2 text-sm"
        >
          <option value="">All statuses</option>
          <option value="active">Active</option>
          <option value="inactive">Inactive</option>
          <option value="blocked">Blocked</option>
        </select>
      </div>

      <section className="rounded-xl border border-border bg-card overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-border bg-muted/40 text-xs uppercase text-muted-foreground">
            <tr>
              <th className="px-4 py-2.5">Code</th>
              <th className="px-4 py-2.5">Party Name</th>
              <th className="px-4 py-2.5">Contact</th>
              <th className="px-4 py-2.5">Open Bills</th>
              <th className="px-4 py-2.5">Outstanding (NPR)</th>
              <th className="px-4 py-2.5">Unapplied</th>
              <th className="px-4 py-2.5">Flags</th>
            </tr>
          </thead>
          <tbody>
            {isLoading ? (
              <tr>
                <td colSpan={7} className="px-4 py-6 text-center text-muted-foreground">
                  Loading parties...
                </td>
              </tr>
            ) : parties.length === 0 ? (
              <tr>
                <td colSpan={7} className="px-4 py-6 text-center text-muted-foreground">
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
                  className={`cursor-pointer border-b border-border last:border-none hover:bg-muted/40 ${
                    selectedPartyId === party.id ? "bg-muted/60" : ""
                  }`}
                >
                  <td className="px-4 py-2.5 font-mono text-xs">{party.busy_party_code}</td>
                  <td className="px-4 py-2.5 font-medium">{party.display_name}</td>
                  <td className="px-4 py-2.5 text-xs text-muted-foreground">
                    {party.primary_phone || party.primary_email || "Missing contact"}
                  </td>
                  <td className="px-4 py-2.5 text-xs">{party.open_invoice_count}</td>
                  <td className="px-4 py-2.5 tabular-nums font-semibold">
                    {formatNpr(party.total_outstanding)}
                  </td>
                  <td className="px-4 py-2.5 tabular-nums text-xs text-emerald-600 dark:text-emerald-400">
                    {formatNpr(party.unapplied_credit)}
                  </td>
                  <td className="px-4 py-2.5 text-xs space-x-1">
                    <span className="rounded-full bg-muted px-2 py-0.5">{formatStatus(party.status)}</span>
                    {(party.opted_out || party.dnc_active) && (
                      <span className="rounded-full bg-destructive/15 px-2 py-0.5 text-destructive">
                        Do Not Contact
                      </span>
                    )}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </section>

      {detail && (
        <section className="rounded-xl border border-border bg-card p-5 space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-lg font-semibold">
                {detail.party.display_name} ({detail.party.busy_party_code})
              </h2>
              <p className="text-xs text-muted-foreground">
                Credit Limit: NPR {detail.party.credit_limit} • Total Outstanding: NPR{" "}
                {detail.party.total_outstanding}
              </p>
            </div>
            {canWriteContacts && (
              <div className="flex flex-wrap items-center gap-2">
                <input
                  value={dncReason}
                  onChange={(e) => setDncReason(e.target.value)}
                  placeholder="DNC / opt-out reason"
                  className="rounded border border-border bg-background px-2.5 py-1 text-xs"
                />
                <input
                  type="date"
                  value={dncReviewDate}
                  onChange={(e) => setDncReviewDate(e.target.value)}
                  title="Review date"
                  className="rounded border border-border bg-background px-2 py-1 text-xs"
                />
                <button
                  type="button"
                  onClick={() => toggleDncMutation.mutate(!detail.party.dnc_active)}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted"
                >
                  <ShieldBan className="h-3.5 w-3.5" />
                  {detail.party.dnc_active ? "Clear DNC Hold" : "Place DNC Hold"}
                </button>
              </div>
            )}
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <div className="space-y-3 rounded-lg border border-border bg-background p-4">
              <h3 className="text-sm font-semibold flex items-center gap-1.5">
                <Phone className="h-4 w-4 text-primary" />
                Contacts ({detail.contacts.length})
              </h3>
              <div className="space-y-2 text-xs">
                {detail.contacts.map((c) => (
                  <div
                    key={c.id}
                    className="flex items-center justify-between rounded border border-border px-3 py-2"
                  >
                    <div>
                      <div className="font-medium">
                        {c.contact_name || "Primary Contact"}{" "}
                        {c.is_primary && (
                          <span className="ml-1 rounded bg-primary/15 px-1.5 py-0.5 text-[10px] text-primary">
                            Primary
                          </span>
                        )}
                      </div>
                      <div className="text-muted-foreground">
                        {c.phone_e164 || "No phone"} • {c.email || "No email"}
                      </div>
                    </div>
                    <div className="flex items-center gap-3 text-right">
                      <div>
                        <div>
                          {c.preferred_channel} ({c.preferred_language})
                        </div>
                        <div className="text-muted-foreground">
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
                          className="rounded border border-border px-2 py-1 text-[11px] hover:bg-muted"
                        >
                          {c.opted_out ? "Re-enable" : "Opt Out"}
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>

              {canWriteContacts && (
                <div className="grid gap-2 pt-2 border-t border-border sm:grid-cols-2">
                  <input
                    value={contactName}
                    onChange={(e) => setContactName(e.target.value)}
                    placeholder="Contact name"
                    className="rounded border border-border bg-card px-2.5 py-1.5 text-xs"
                  />
                  <input
                    value={phone}
                    onChange={(e) => setPhone(e.target.value)}
                    placeholder="Nepal mobile (+97798...)"
                    className="rounded border border-border bg-card px-2.5 py-1.5 text-xs"
                  />
                  <input
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="Email"
                    className="rounded border border-border bg-card px-2.5 py-1.5 text-xs"
                  />
                  <div className="flex gap-2">
                    <select
                      value={channel}
                      onChange={(e) => setChannel(e.target.value)}
                      className="flex-1 rounded border border-border bg-card px-2 py-1.5 text-xs"
                    >
                      <option value="whatsapp">WhatsApp</option>
                      <option value="sms">SMS</option>
                      <option value="email">Email</option>
                    </select>
                    <select
                      value={language}
                      onChange={(e) => setLanguage(e.target.value)}
                      className="rounded border border-border bg-card px-2 py-1.5 text-xs"
                    >
                      <option value="en">EN</option>
                      <option value="ne">NE</option>
                    </select>
                  </div>
                  <button
                    type="button"
                    onClick={() => addContactMutation.mutate()}
                    disabled={addContactMutation.isPending}
                    className="sm:col-span-2 inline-flex items-center justify-center gap-1.5 rounded bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground"
                  >
                    <UserPlus className="h-3.5 w-3.5" />
                    Add Contact
                  </button>
                </div>
              )}
            </div>

            <div className="space-y-3 rounded-lg border border-border bg-background p-4">
              <h3 className="text-sm font-semibold">Account Notes & Recent Invoices</h3>
              {canWriteNotes && (
                <div className="space-y-2">
                  <textarea
                    rows={2}
                    value={noteInput}
                    onChange={(e) => setNoteInput(e.target.value)}
                    placeholder="Account notes..."
                    className="w-full rounded border border-border bg-card px-2.5 py-1.5 text-xs"
                  />
                  <button
                    type="button"
                    onClick={() => saveNotesMutation.mutate()}
                    className="rounded border border-border px-3 py-1 text-xs font-medium hover:bg-muted"
                  >
                    Save Notes
                  </button>
                </div>
              )}
              <div className="max-h-48 overflow-y-auto divide-y divide-border rounded border border-border">
                {detail.invoices.map((inv) => (
                  <div
                    key={inv.id}
                    className="flex items-center justify-between px-3 py-2 text-xs"
                  >
                    <div>
                      <span className="font-medium">{inv.invoice_number}</span>
                      <span className="ml-2 text-muted-foreground">
                        {inv.due_date ?? "No due date"}
                      </span>
                    </div>
                    <div className="font-mono">
                      NPR {inv.outstanding_amount}{" "}
                      <span className="ml-1 rounded bg-muted px-1 py-0.5 font-sans">
                        {inv.status}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </section>
      )}
    </div>
  );
}