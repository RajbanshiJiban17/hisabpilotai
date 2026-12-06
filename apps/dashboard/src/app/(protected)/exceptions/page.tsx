"use client";

import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, ArrowUpRight, CheckCircle2, MessageSquarePlus } from "lucide-react";

import {
  ApiError,
  apiFetch,
  type AuthStatus,
  type ExceptionItemRecord,
} from "@/lib/api";
import { formatDateTime, formatExceptionType, formatStatus } from "@/lib/format";

export default function ExceptionsPage() {
  const queryClient = useQueryClient();
  const [statusFilter, setStatusFilter] = useState("open");
  const [typeFilter, setTypeFilter] = useState("");
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [commentBody, setCommentBody] = useState("");
  const [resolutionReason, setResolutionReason] = useState("verified_with_busy");
  const [resolutionNotes, setResolutionNotes] = useState("");
  const [escalateReason, setEscalateReason] = useState("Requires senior financial review");
  const [feedback, setFeedback] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const { data: auth } = useQuery<AuthStatus>({
    queryKey: ["auth", "me"],
    queryFn: () => apiFetch<AuthStatus>("/auth/me"),
  });

  const canResolve = Boolean(
    auth && ["owner_admin", "accounts_manager", "supervisor_approver"].includes(auth.user.role),
  );

  const params = new URLSearchParams();
  if (statusFilter) params.set("status", statusFilter);
  if (typeFilter) params.set("exception_type", typeFilter);
  const qs = params.toString();

  const { data: items = [], isLoading } = useQuery<ExceptionItemRecord[], ApiError>({
    queryKey: ["exceptions", statusFilter, typeFilter],
    queryFn: () => apiFetch<ExceptionItemRecord[]>(`/exceptions${qs ? `?${qs}` : ""}`),
  });

  const selected = items.find((item) => item.id === selectedId) ?? items[0] ?? null;

  const commentMutation = useMutation({
    mutationFn: () =>
      apiFetch<ExceptionItemRecord>(`/exceptions/${selected?.id}/comments`, {
        method: "POST",
        body: JSON.stringify({ body: commentBody }),
      }),
    onSuccess: () => {
      setErrorMsg(null);
      setCommentBody("");
      setFeedback("Comment recorded.");
      void queryClient.invalidateQueries({ queryKey: ["exceptions"] });
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const assignMeMutation = useMutation({
    mutationFn: () =>
      apiFetch<ExceptionItemRecord>(`/exceptions/${selected?.id}/assign`, {
        method: "POST",
        body: JSON.stringify({ owner_user_id: auth?.user.id ?? null }),
      }),
    onSuccess: () => {
      setErrorMsg(null);
      setFeedback("Assigned to you.");
      void queryClient.invalidateQueries({ queryKey: ["exceptions"] });
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const escalateMutation = useMutation({
    mutationFn: () =>
      apiFetch<ExceptionItemRecord>(`/exceptions/${selected?.id}/escalate`, {
        method: "POST",
        body: JSON.stringify({ reason: escalateReason }),
      }),
    onSuccess: () => {
      setErrorMsg(null);
      setFeedback("Exception escalated.");
      void queryClient.invalidateQueries({ queryKey: ["exceptions"] });
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const resolveMutation = useMutation({
    mutationFn: (targetStatus: "resolved" | "dismissed") =>
      apiFetch<ExceptionItemRecord>(`/exceptions/${selected?.id}/resolve`, {
        method: "POST",
        body: JSON.stringify({
          status: targetStatus,
          resolution_reason: resolutionReason,
          resolution_notes: resolutionNotes || null,
        }),
      }),
    onSuccess: (res) => {
      setErrorMsg(null);
      setResolutionNotes("");
      setFeedback(`Exception #${res.id} marked ${res.status}.`);
      void queryClient.invalidateQueries({ queryKey: ["exceptions"] });
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight flex items-center gap-2">
          <AlertCircle className="h-6 w-6 text-primary" />
          Exception Centre
        </h1>
        <p className="text-xs text-muted-foreground">
          Central inbox for unmatched payments, similar parties, disputed balances, missing contacts, and import errors.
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
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded-lg border border-border bg-card px-3 py-2 text-sm"
        >
          <option value="">All statuses</option>
          <option value="open">Open</option>
          <option value="in_progress">In Progress</option>
          <option value="resolved">Resolved</option>
          <option value="dismissed">Dismissed</option>
        </select>
        <select
          value={typeFilter}
          onChange={(e) => setTypeFilter(e.target.value)}
          className="rounded-lg border border-border bg-card px-3 py-2 text-sm"
        >
          <option value="">All exception types</option>
          <option value="unmatched_payment">Unmatched Payment</option>
          <option value="ambiguous_party">Ambiguous Party</option>
          <option value="missing_contact">Missing Contact</option>
          <option value="duplicate_party">Duplicate Party</option>
          <option value="disputed_balance">Disputed Balance</option>
          <option value="import_error">Import Error</option>
          <option value="high_value_approval">High Value Approval</option>
          <option value="channel_failure">Channel Failure</option>
          <option value="stale_data">Stale Data</option>
        </select>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <section className="rounded-xl border border-border bg-card divide-y divide-border max-h-[600px] overflow-y-auto">
          {isLoading ? (
            <div className="p-6 text-sm text-muted-foreground">Loading exceptions...</div>
          ) : items.length === 0 ? (
            <div className="p-6 text-sm text-muted-foreground">
              No exceptions matched your filter.
            </div>
          ) : (
            items.map((exc) => (
              <div
                key={exc.id}
                onClick={() => setSelectedId(exc.id)}
                className={`cursor-pointer p-4 transition-colors hover:bg-muted/40 ${
                  selected?.id === exc.id ? "bg-muted/60" : ""
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-xs">
                    <span className="text-muted-foreground">#{exc.id}</span>
                    <span className="font-semibold text-sm">
                      {formatExceptionType(exc.exception_type)}
                    </span>
                    <span
                      className={`rounded-full px-2 py-0.5 font-medium capitalize ${
                        exc.severity === "critical" || exc.severity === "high"
                          ? "bg-destructive/15 text-destructive"
                          : "bg-amber-500/15 text-amber-600 dark:text-amber-400"
                      }`}
                    >
                      {exc.severity}
                    </span>
                    {exc.escalated && (
                      <span className="rounded-full bg-destructive/20 px-2 py-0.5 text-[10px] font-semibold text-destructive">
                        Escalated
                      </span>
                    )}
                  </div>
                  <span className="rounded-full bg-muted px-2.5 py-0.5 text-xs font-medium">
                    {formatStatus(exc.status)}
                  </span>
                </div>
                <p className="mt-1.5 text-xs text-muted-foreground">{exc.details}</p>
                <div className="mt-2 text-[11px] text-muted-foreground">
                  Entity: {exc.linked_entity_type} #{exc.linked_entity_id} • Owner:{" "}
                  {exc.owner_name ?? "Unassigned"}
                </div>
              </div>
            ))
          )}
        </section>

        <section className="rounded-xl border border-border bg-card p-5 space-y-4">
          {!selected ? (
            <div className="text-sm text-muted-foreground">Select an exception to inspect.</div>
          ) : (
            <>
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <h2 className="text-base font-semibold">
                    {formatExceptionType(selected.exception_type)} (#{selected.id})
                  </h2>
                  <p className="mt-1 text-xs text-muted-foreground">{selected.details}</p>
                </div>
                {canResolve && (
                  <div className="flex gap-2">
                    <button
                      type="button"
                      onClick={() => assignMeMutation.mutate()}
                      className="rounded border border-border px-2.5 py-1 text-xs hover:bg-muted"
                    >
                      Assign to Me
                    </button>
                    <button
                      type="button"
                      onClick={() => escalateMutation.mutate()}
                      className="inline-flex items-center gap-1 rounded border border-destructive/40 px-2.5 py-1 text-xs text-destructive hover:bg-destructive/10"
                    >
                      <ArrowUpRight className="h-3.5 w-3.5" />
                      Escalate
                    </button>
                  </div>
                )}
              </div>

              {canResolve && (
                <div className="rounded-lg border border-border bg-background p-3 space-y-2">
                  <div className="text-xs font-semibold">Resolution / Escalation Controls</div>
                  <div className="grid gap-2 sm:grid-cols-2">
                    <input
                      value={resolutionReason}
                      onChange={(e) => setResolutionReason(e.target.value)}
                      placeholder="Resolution reason code"
                      className="rounded border border-border bg-card px-2.5 py-1.5 text-xs"
                    />
                    <input
                      value={escalateReason}
                      onChange={(e) => setEscalateReason(e.target.value)}
                      placeholder="Escalation reason"
                      className="rounded border border-border bg-card px-2.5 py-1.5 text-xs"
                    />
                  </div>
                  <input
                    value={resolutionNotes}
                    onChange={(e) => setResolutionNotes(e.target.value)}
                    placeholder="Resolution notes..."
                    className="w-full rounded border border-border bg-card px-2.5 py-1.5 text-xs"
                  />
                  <div className="flex gap-2">
                    <button
                      type="button"
                      onClick={() => resolveMutation.mutate("resolved")}
                      className="inline-flex items-center gap-1 rounded bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground"
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      Resolve
                    </button>
                    <button
                      type="button"
                      onClick={() => resolveMutation.mutate("dismissed")}
                      className="rounded border border-border px-3 py-1.5 text-xs hover:bg-muted"
                    >
                      Dismiss
                    </button>
                  </div>
                </div>
              )}

              <div className="space-y-2">
                <div className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                  Activity & Comments ({selected.comments.length})
                </div>
                <div className="max-h-48 overflow-y-auto space-y-2 rounded border border-border bg-background p-3">
                  {selected.comments.length === 0 ? (
                    <div className="text-xs text-muted-foreground">No comments or events yet.</div>
                  ) : (
                    selected.comments.map((c) => (
                      <div key={c.id} className="border-b border-border/60 pb-2 last:border-none last:pb-0 text-xs">
                        <div className="flex items-center justify-between text-[11px] text-muted-foreground">
                          <span className="font-semibold text-foreground">
                            {c.author_name || "System"} • {c.event_type}
                          </span>
                          <span>{formatDateTime(c.created_at)}</span>
                        </div>
                        <div className="mt-0.5">{c.body}</div>
                      </div>
                    ))
                  )}
                </div>

                <div className="flex gap-2">
                  <input
                    value={commentBody}
                    onChange={(e) => setCommentBody(e.target.value)}
                    placeholder="Add audit note or comment..."
                    className="flex-1 rounded border border-border bg-background px-3 py-1.5 text-xs"
                  />
                  <button
                    type="button"
                    disabled={!commentBody.trim() || commentMutation.isPending}
                    onClick={() => commentMutation.mutate()}
                    className="inline-flex items-center gap-1 rounded border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted"
                  >
                    <MessageSquarePlus className="h-3.5 w-3.5" />
                    Comment
                  </button>
                </div>
              </div>
            </>
          )}
        </section>
      </div>
    </div>
  );
}