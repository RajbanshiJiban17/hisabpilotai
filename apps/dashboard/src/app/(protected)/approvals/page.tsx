"use client";

import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  ApiError,
  apiFetch,
  type ApprovalTaskRecord,
  type AuthStatus,
  type UserRecord,
} from "@/lib/api";
import {
  formatChannel,
  formatDateTime,
  formatNpr,
  formatShortDate,
  formatStage,
  formatStatus,
} from "@/lib/format";

const DECIDE_ROLES = new Set(["owner_admin", "supervisor_approver"]);
const USER_LIST_ROLES = new Set(["owner_admin"]);

function decisionBadge(decision: string, escalated: boolean): string {
  if (decision === "approved" || decision === "edited_approved") {
    return "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300";
  }
  if (decision === "rejected") {
    return "bg-rose-500/15 text-rose-700 dark:text-rose-300";
  }
  if (escalated) {
    return "bg-amber-500/20 text-amber-700 dark:text-amber-300";
  }
  return "bg-muted text-muted-foreground";
}

export default function ApprovalsPage() {
  const qc = useQueryClient();
  const [filterDecision, setFilterDecision] = useState<string>("pending");
  const [selectedTaskId, setSelectedTaskId] = useState<number | null>(null);
  const [editedText, setEditedText] = useState("");
  const [comments, setComments] = useState("");
  const [deferUntil, setDeferUntil] = useState("");
  const [assigneeId, setAssigneeId] = useState<string>("");
  const [bannerMsg, setBannerMsg] = useState<string | null>(null);
  const [bannerErr, setBannerErr] = useState<string | null>(null);

  const { data: auth } = useQuery<AuthStatus>({
    queryKey: ["auth", "me"],
    queryFn: () => apiFetch<AuthStatus>("/auth/me"),
  });
  const canDecide = Boolean(auth && DECIDE_ROLES.has(auth.user.role));
  const canListUsers = Boolean(auth && USER_LIST_ROLES.has(auth.user.role));

  const { data: tasks = [], isLoading } = useQuery<ApprovalTaskRecord[]>({
    queryKey: ["approvals", filterDecision],
    queryFn: () => {
      const qs = filterDecision ? `?decision=${filterDecision}` : "";
      return apiFetch<ApprovalTaskRecord[]>(`/approvals${qs}`);
    },
  });

  const { data: users = [] } = useQuery<UserRecord[]>({
    queryKey: ["users", "approvals-assign"],
    queryFn: () => apiFetch<UserRecord[]>("/users"),
    enabled: canListUsers,
  });

  const selectedTask = tasks.find((t) => t.id === selectedTaskId) ?? tasks[0] ?? null;

  const invalidate = () => {
    void qc.invalidateQueries({ queryKey: ["approvals"] });
    void qc.invalidateQueries({ queryKey: ["notifications"] });
    void qc.invalidateQueries({ queryKey: ["exceptions"] });
  };

  const decideMut = useMutation({
    mutationFn: ({
      taskId,
      action,
    }: {
      taskId: number;
      action: "approve" | "edit_approve" | "reject" | "defer";
    }) =>
      apiFetch<ApprovalTaskRecord>(`/approvals/${taskId}/decide`, {
        method: "POST",
        body: JSON.stringify({
          action,
          edited_content: action === "edit_approve" ? editedText : null,
          comments: comments.trim() || null,
          deferred_until: action === "defer" && deferUntil ? new Date(deferUntil).toISOString() : null,
        }),
      }),
    onSuccess: (res) => {
      setBannerErr(null);
      setComments("");
      setBannerMsg(`Approval #${res.id} marked '${formatStatus(res.decision)}'.`);
      invalidate();
    },
    onError: (e: Error) => {
      setBannerErr(e instanceof ApiError ? e.message : "Approval action failed");
    },
  });

  const assignMut = useMutation({
    mutationFn: ({ taskId, userId }: { taskId: number; userId: number }) =>
      apiFetch<ApprovalTaskRecord>(`/approvals/${taskId}/assign`, {
        method: "POST",
        body: JSON.stringify({ assigned_to_user_id: userId }),
      }),
    onSuccess: (res) => {
      setBannerErr(null);
      setBannerMsg(`Task #${res.id} assigned to ${res.assigned_to_name || "reviewer"}.`);
      invalidate();
    },
    onError: (e: Error) => {
      setBannerErr(e instanceof ApiError ? e.message : "Assignment failed");
    },
  });

  const escalateMut = useMutation({
    mutationFn: () =>
      apiFetch<{ company_id: number; escalated_count: number }>("/approvals/escalate", {
        method: "POST",
      }),
    onSuccess: (res) => {
      setBannerErr(null);
      setBannerMsg(`Escalation check finished: ${res.escalated_count} overdue task(s) escalated.`);
      invalidate();
    },
    onError: (e: Error) => {
      setBannerErr(e instanceof ApiError ? e.message : "Escalation failed");
    },
  });

  const approverUsers = users.filter(
    (u) => u.is_active && DECIDE_ROLES.has(u.role),
  );

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Approval Centre</h1>
          <p className="text-xs text-muted-foreground">
            High-value, escalated, and final-notice reminders hold here and never dispatch before explicit approval.
          </p>
        </div>
        {canDecide && (
          <button
            type="button"
            onClick={() => escalateMut.mutate()}
            disabled={escalateMut.isPending}
            className="rounded-md border border-border bg-card px-3 py-1.5 text-xs font-medium hover:bg-muted"
          >
            {escalateMut.isPending ? "Checking..." : "Check & Escalate Overdue"}
          </button>
        )}
      </div>

      {bannerMsg && (
        <div className="rounded-md border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-700 dark:text-emerald-300">
          {bannerMsg}
        </div>
      )}
      {bannerErr && (
        <div className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
          {bannerErr}
        </div>
      )}

      <div className="flex flex-wrap gap-1 border-b border-border pb-2">
        {(
          [
            ["pending", "Pending Approvals"],
            ["deferred", "Deferred"],
            ["", "All History"],
          ] as [string, string][]
        ).map(([val, label]) => (
          <button
            key={label}
            type="button"
            onClick={() => {
              setFilterDecision(val);
              setSelectedTaskId(null);
            }}
            className={`rounded-md px-3 py-1.5 text-xs font-medium ${
              filterDecision === val
                ? "bg-primary text-primary-foreground"
                : "text-muted-foreground hover:bg-muted"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <div className="overflow-x-auto rounded-lg border border-border bg-card lg:col-span-2">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-border bg-muted/50 text-muted-foreground">
              <tr>
                <th className="px-3 py-2 font-medium">Customer &amp; Invoices</th>
                <th className="px-3 py-2 font-medium">Trigger Reason</th>
                <th className="px-3 py-2 text-right font-medium">Amount</th>
                <th className="px-3 py-2 font-medium">Status</th>
                <th className="px-3 py-2 font-medium">Assigned</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {isLoading ? (
                <tr>
                  <td colSpan={5} className="px-3 py-6 text-center text-muted-foreground">
                    Loading approval queue...
                  </td>
                </tr>
              ) : tasks.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-3 py-6 text-center text-muted-foreground">
                    No approval tasks in this view.
                  </td>
                </tr>
              ) : (
                tasks.map((t) => (
                  <tr
                    key={t.id}
                    onClick={() => {
                      setSelectedTaskId(t.id);
                      setEditedText(t.proposed_content);
                      setAssigneeId(t.assigned_to_user_id ? String(t.assigned_to_user_id) : "");
                    }}
                    className={`cursor-pointer hover:bg-muted/40 ${
                      selectedTask?.id === t.id ? "bg-muted/60" : ""
                    }`}
                  >
                    <td className="px-3 py-2">
                      <div className="font-medium">{t.party_name}</div>
                      <div className="text-[11px] text-muted-foreground">
                        {t.invoice_refs.join(", ")} · {formatStage(t.stage)} ({formatChannel(t.channel)})
                      </div>
                    </td>
                    <td className="px-3 py-2 text-[11px] text-muted-foreground">{t.trigger_reason}</td>
                    <td className="px-3 py-2 text-right font-medium tabular-nums">
                      {t.amount_npr ? formatNpr(t.amount_npr) : "—"}
                    </td>
                    <td className="px-3 py-2">
                      <span
                        className={`inline-block rounded-full px-2 py-0.5 text-[11px] font-medium ${decisionBadge(
                          t.decision,
                          t.escalated,
                        )}`}
                      >
                        {formatStatus(t.decision)}
                      </span>
                      {t.escalated && (
                        <div className="mt-0.5 text-[10px] font-medium text-amber-600 dark:text-amber-400">
                          Escalated
                        </div>
                      )}
                    </td>
                    <td className="px-3 py-2 text-[11px] text-muted-foreground">
                      {t.assigned_to_name || "Unassigned"}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        <div className="rounded-lg border border-border bg-card p-4 text-xs">
          <h2 className="text-sm font-semibold">Approval Decision Panel</h2>
          {!selectedTask ? (
            <p className="mt-2 text-muted-foreground">
              Select a pending approval item to review verified balance, prior reminders, and proposed message wording.
            </p>
          ) : (
            <div className="mt-3 space-y-3">
              <div className="rounded border border-border bg-muted/30 p-2.5 space-y-1">
                <div className="font-semibold">
                  {selectedTask.party_name} ({selectedTask.party_code})
                </div>
                <div className="text-muted-foreground">
                  Outstanding: <span className="font-semibold text-foreground">{selectedTask.amount_npr ? formatNpr(selectedTask.amount_npr) : "—"}</span> · Due:{" "}
                  {formatShortDate(selectedTask.due_date)}
                </div>
                <div className="text-[11px] text-muted-foreground">
                  Invoices: {selectedTask.invoice_refs.join(", ")}
                </div>
                <div className="text-[11px] text-amber-700 dark:text-amber-300">
                  Rule Trigger: {selectedTask.trigger_reason}
                </div>
                {selectedTask.decided_at && (
                  <div className="text-[11px] text-muted-foreground">
                    Decided by {selectedTask.decided_by_name || `#${selectedTask.decided_by_user_id}`} on{" "}
                    {formatDateTime(selectedTask.decided_at)}
                  </div>
                )}
              </div>

              {canListUsers && ["pending", "deferred"].includes(selectedTask.decision) && (
                <div className="flex items-center gap-2">
                  <select
                    value={assigneeId}
                    onChange={(e) => setAssigneeId(e.target.value)}
                    className="flex-1 rounded border border-border bg-background px-2 py-1.5"
                  >
                    <option value="">Assign reviewer...</option>
                    {approverUsers.map((u) => (
                      <option key={u.id} value={u.id}>
                        {u.full_name}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    disabled={!assigneeId || assignMut.isPending}
                    onClick={() =>
                      assignMut.mutate({ taskId: selectedTask.id, userId: Number(assigneeId) })
                    }
                    className="rounded border border-border px-2.5 py-1.5 font-medium hover:bg-muted disabled:opacity-50"
                  >
                    Assign
                  </button>
                </div>
              )}

              <div>
                <label className="mb-1 block font-medium">Proposed Reminder Wording</label>
                <textarea
                  rows={4}
                  value={
                    selectedTask.id === selectedTaskId
                      ? editedText || selectedTask.proposed_content
                      : selectedTask.proposed_content
                  }
                  onChange={(e) => {
                    setSelectedTaskId(selectedTask.id);
                    setEditedText(e.target.value);
                  }}
                  readOnly={!canDecide || !["pending", "deferred"].includes(selectedTask.decision)}
                  className="w-full rounded border border-border bg-background p-2 text-xs"
                />
              </div>

              {canDecide && ["pending", "deferred"].includes(selectedTask.decision) && (
                <>
                  <div>
                    <label className="mb-1 block font-medium">Reviewer Comments (required to reject)</label>
                    <input
                      type="text"
                      value={comments}
                      onChange={(e) => setComments(e.target.value)}
                      placeholder="Add reason or instructions..."
                      className="w-full rounded border border-border bg-background px-2.5 py-1.5"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-[11px] text-muted-foreground">
                      Defer Until (optional, defaults +24h)
                    </label>
                    <input
                      type="datetime-local"
                      value={deferUntil}
                      onChange={(e) => setDeferUntil(e.target.value)}
                      className="w-full rounded border border-border bg-background px-2 py-1"
                    />
                  </div>

                  <div className="grid grid-cols-2 gap-2 pt-1">
                    <button
                      type="button"
                      disabled={decideMut.isPending}
                      onClick={() => decideMut.mutate({ taskId: selectedTask.id, action: "approve" })}
                      className="rounded-md bg-emerald-600 px-3 py-1.5 font-medium text-white hover:opacity-90"
                    >
                      Approve
                    </button>
                    <button
                      type="button"
                      disabled={decideMut.isPending}
                      onClick={() =>
                        decideMut.mutate({ taskId: selectedTask.id, action: "edit_approve" })
                      }
                      className="rounded-md bg-primary px-3 py-1.5 font-medium text-primary-foreground hover:opacity-90"
                    >
                      Edit &amp; Approve
                    </button>
                    <button
                      type="button"
                      disabled={decideMut.isPending}
                      onClick={() => decideMut.mutate({ taskId: selectedTask.id, action: "defer" })}
                      className="rounded-md border border-border px-3 py-1.5 font-medium hover:bg-muted"
                    >
                      Defer
                    </button>
                    <button
                      type="button"
                      disabled={decideMut.isPending}
                      onClick={() => decideMut.mutate({ taskId: selectedTask.id, action: "reject" })}
                      className="rounded-md border border-destructive/50 px-3 py-1.5 font-medium text-destructive hover:bg-destructive/10"
                    >
                      Reject
                    </button>
                  </div>
                </>
              )}

              <div className="space-y-1.5 border-t border-border pt-2">
                <div className="font-medium">
                  Prior Reminder History ({selectedTask.prior_history.length})
                </div>
                {selectedTask.prior_history.length === 0 ? (
                  <p className="text-[11px] text-muted-foreground">No prior reminders for this party.</p>
                ) : (
                  selectedTask.prior_history.map((h) => (
                    <div key={h.notification_id} className="rounded border border-border p-2 text-[11px]">
                      <div className="flex justify-between font-medium">
                        <span>
                          {formatStage(h.stage)} · {formatChannel(h.channel)}
                        </span>
                        <span>{formatStatus(h.status)}</span>
                      </div>
                      <div className="text-muted-foreground">
                        {h.amount_npr ? formatNpr(h.amount_npr) : ""} · {formatDateTime(h.sent_at || h.created_at)}
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
