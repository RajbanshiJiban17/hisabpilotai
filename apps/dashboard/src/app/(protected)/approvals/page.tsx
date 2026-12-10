"use client";

import React, { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ShieldCheck } from "lucide-react";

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
import {
  DataTablePagination,
  NoticeBar,
  PageHeader,
  paginateSlice,
  StatusPill,
  TableSearchInput,
  type PillTone,
} from "@/components/ui/WorkspacePrimitives";

const DECIDE_ROLES = new Set(["owner_admin", "supervisor_approver"]);
const USER_LIST_ROLES = new Set(["owner_admin"]);

function decisionTone(decision: string, escalated: boolean): PillTone {
  if (decision === "approved" || decision === "edited_approved") return "success";
  if (decision === "rejected") return "danger";
  if (escalated || decision === "deferred") return "warning";
  return "primary";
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
  const [searchTerm, setSearchTerm] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(15);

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

  const filteredTasks = useMemo(() => {
    const term = searchTerm.trim().toLowerCase();
    if (!term) return tasks;
    return tasks.filter(
      (t) =>
        t.party_name.toLowerCase().includes(term) ||
        t.trigger_reason.toLowerCase().includes(term) ||
        t.invoice_refs.some((inv) => inv.toLowerCase().includes(term)),
    );
  }, [tasks, searchTerm]);

  const pagedTasks = useMemo(
    () => paginateSlice(filteredTasks, page, pageSize),
    [filteredTasks, page, pageSize],
  );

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
          deferred_until:
            action === "defer" && deferUntil ? new Date(deferUntil).toISOString() : null,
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
      setBannerMsg(
        `Escalation check finished: ${res.escalated_count} overdue task(s) escalated.`,
      );
      invalidate();
    },
    onError: (e: Error) => {
      setBannerErr(e instanceof ApiError ? e.message : "Escalation failed");
    },
  });

  const approverUsers = users.filter((u) => u.is_active && DECIDE_ROLES.has(u.role));

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Human-in-the-Loop Sign-off"
        title="Approval Centre"
        subtitle="High-value, escalated, and final-notice reminders hold here and never dispatch before explicit approval."
        actions={
          canDecide && (
            <button
              type="button"
              onClick={() => escalateMut.mutate()}
              disabled={escalateMut.isPending}
              className="khata-btn-outline"
            >
              <ShieldCheck className="h-3.5 w-3.5 text-accent-warm" />
              {escalateMut.isPending ? "Checking..." : "Check & Escalate Overdue"}
            </button>
          )
        }
      />

      {bannerMsg && <NoticeBar tone="success">{bannerMsg}</NoticeBar>}
      {bannerErr && <NoticeBar tone="danger">{bannerErr}</NoticeBar>}

      <div className="flex flex-wrap items-center justify-between gap-3">
      <div className="inline-flex rounded-md border border-border bg-surface-subtle p-1">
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
              setPage(1);
            }}
            className={`rounded px-3.5 py-1.5 text-xs font-semibold transition-colors ${
              filterDecision === val
                ? "bg-card text-foreground shadow-sm"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            {label}
          </button>
        ))}
      </div>
      <TableSearchInput
        value={searchTerm}
        onChange={(v) => {
          setSearchTerm(v);
          setPage(1);
        }}
        placeholder="Search customer, invoice ref, or reason..."
        ariaLabel="Search approval tasks"
      />
      </div>

      <div className="grid gap-5 lg:grid-cols-12">
        <div className="khata-sheet overflow-hidden lg:col-span-7">
          <div className="khata-table-viewport">
          <table className="khata-table khata-table-compact">
            <thead>
              <tr>
                <th>Customer &amp; Invoices</th>
                <th>Trigger Reason</th>
                <th className="text-right">Amount</th>
                <th>Status</th>
                <th>Assigned</th>
              </tr>
            </thead>
            <tbody>
              {isLoading ? (
                <tr>
                  <td colSpan={5} className="py-8 text-center text-xs text-muted-foreground">
                    Loading approval queue...
                  </td>
                </tr>
              ) : pagedTasks.items.length === 0 ? (
                <tr>
                  <td colSpan={5} className="py-8 text-center text-xs text-muted-foreground">
                    No approval tasks in this view.
                  </td>
                </tr>
              ) : (
                pagedTasks.items.map((t) => (
                  <tr
                    key={t.id}
                    onClick={() => {
                      setSelectedTaskId(t.id);
                      setEditedText(t.proposed_content);
                      setAssigneeId(t.assigned_to_user_id ? String(t.assigned_to_user_id) : "");
                    }}
                    className={`cursor-pointer ${
                      selectedTask?.id === t.id ? "bg-primary/5" : ""
                    }`}
                  >
                    <td>
                      <div className="font-semibold text-foreground">{t.party_name}</div>
                      <div className="mt-0.5 font-mono text-[11px] text-muted-foreground">
                        {t.invoice_refs.join(", ")} · {formatStage(t.stage)} (
                        {formatChannel(t.channel)})
                      </div>
                    </td>
                    <td className="text-xs text-muted-foreground">{t.trigger_reason}</td>
                    <td className="ledger-nums text-right font-mono font-semibold text-foreground">
                      {t.amount_npr ? formatNpr(t.amount_npr) : "—"}
                    </td>
                    <td>
                      <StatusPill
                        label={formatStatus(t.decision)}
                        tone={decisionTone(t.decision, t.escalated)}
                      />
                      {t.escalated && (
                        <div className="mt-1 text-[10px] font-semibold uppercase tracking-wide text-accent-warm">
                          Escalated
                        </div>
                      )}
                    </td>
                    <td className="text-xs text-muted-foreground">
                      {t.assigned_to_name || "Unassigned"}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
          </div>
          <DataTablePagination
            page={pagedTasks.currentPage}
            totalPages={pagedTasks.totalPages}
            total={pagedTasks.total}
            pageSize={pageSize}
            onPageChange={setPage}
            onPageSizeChange={(n) => {
              setPageSize(n);
              setPage(1);
            }}
            itemLabel="approvals"
          />
        </div>

        <aside className="khata-sheet border-t-2 border-t-primary p-5 text-xs lg:col-span-5">
          <div className="border-b border-border pb-3">
            <h2 className="text-sm font-bold tracking-tight">Approval Decision Workbench</h2>
            <p className="text-[11px] text-muted-foreground">
              Verify invoice total, prior touchpoints, and message phrasing before release.
            </p>
          </div>

          {!selectedTask ? (
            <p className="py-8 text-center text-muted-foreground">
              Select a row on the left to inspect verified balance and draft text.
            </p>
          ) : (
            <div className="mt-4 space-y-4">
              <div className="rounded-md border border-border bg-surface-subtle/60 p-3.5 space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-bold text-foreground">
                    {selectedTask.party_name}
                  </span>
                  <span className="font-mono text-[11px] text-muted-foreground">
                    {selectedTask.party_code}
                  </span>
                </div>
                <div className="flex flex-wrap items-center gap-3 text-xs">
                  <span>
                    Outstanding:{" "}
                    <strong className="ledger-nums font-mono text-primary">
                      {selectedTask.amount_npr ? formatNpr(selectedTask.amount_npr) : "—"}
                    </strong>
                  </span>
                  <span className="text-border">|</span>
                  <span>Due: {formatShortDate(selectedTask.due_date)}</span>
                </div>
                <div className="font-mono text-[11px] text-muted-foreground">
                  Bills: {selectedTask.invoice_refs.join(", ")}
                </div>
                <div className="text-[11px] font-medium text-accent-warm">
                  Rule Trigger: {selectedTask.trigger_reason}
                </div>
                {selectedTask.decided_at && (
                  <div className="text-[11px] text-muted-foreground">
                    Decided by {selectedTask.decided_by_name || `#${selectedTask.decided_by_user_id}`}{" "}
                    on {formatDateTime(selectedTask.decided_at)}
                  </div>
                )}
              </div>

              {canListUsers && ["pending", "deferred"].includes(selectedTask.decision) && (
                <div className="flex items-center gap-2">
                  <select
                    value={assigneeId}
                    onChange={(e) => setAssigneeId(e.target.value)}
                    className="khata-input flex-1 py-1.5 text-xs"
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
                    className="khata-btn-outline"
                  >
                    Assign
                  </button>
                </div>
              )}

              <div>
                <label className="mb-1.5 block text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                  Proposed Reminder Wording
                </label>
                <textarea
                  rows={5}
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
                  className="khata-input w-full font-sans text-xs leading-relaxed"
                />
              </div>

              {canDecide && ["pending", "deferred"].includes(selectedTask.decision) && (
                <>
                  <div>
                    <label className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                      Reviewer Comments (required to reject)
                    </label>
                    <input
                      type="text"
                      value={comments}
                      onChange={(e) => setComments(e.target.value)}
                      placeholder="Add reason or supervisor instruction..."
                      className="khata-input w-full text-xs"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                      Defer Until (optional, defaults +24h)
                    </label>
                    <input
                      type="datetime-local"
                      value={deferUntil}
                      onChange={(e) => setDeferUntil(e.target.value)}
                      className="khata-input w-full text-xs"
                    />
                  </div>

                  <div className="grid grid-cols-2 gap-2 pt-1">
                    <button
                      type="button"
                      disabled={decideMut.isPending}
                      onClick={() => decideMut.mutate({ taskId: selectedTask.id, action: "approve" })}
                      className="khata-btn-primary bg-emerald-700 hover:bg-emerald-800"
                    >
                      Approve
                    </button>
                    <button
                      type="button"
                      disabled={decideMut.isPending}
                      onClick={() =>
                        decideMut.mutate({ taskId: selectedTask.id, action: "edit_approve" })
                      }
                      className="khata-btn-primary"
                    >
                      Edit &amp; Approve
                    </button>
                    <button
                      type="button"
                      disabled={decideMut.isPending}
                      onClick={() => decideMut.mutate({ taskId: selectedTask.id, action: "defer" })}
                      className="khata-btn-outline"
                    >
                      Defer
                    </button>
                    <button
                      type="button"
                      disabled={decideMut.isPending}
                      onClick={() => decideMut.mutate({ taskId: selectedTask.id, action: "reject" })}
                      className="khata-btn-outline border-destructive/40 text-destructive hover:bg-destructive/10"
                    >
                      Reject
                    </button>
                  </div>
                </>
              )}

              <div className="space-y-2 border-t border-border pt-3">
                <div className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                  Prior Reminder History ({selectedTask.prior_history.length})
                </div>
                {selectedTask.prior_history.length === 0 ? (
                  <p className="text-[11px] text-muted-foreground">
                    No prior reminders sent to this party.
                  </p>
                ) : (
                  <div className="space-y-1.5">
                    {selectedTask.prior_history.map((h) => (
                      <div
                        key={h.notification_id}
                        className="rounded-md border border-border bg-background/70 px-3 py-2 text-[11px]"
                      >
                        <div className="flex justify-between font-semibold">
                          <span>
                            {formatStage(h.stage)} · {formatChannel(h.channel)}
                          </span>
                          <span>{formatStatus(h.status)}</span>
                        </div>
                        <div className="mt-0.5 text-muted-foreground">
                          {h.amount_npr ? formatNpr(h.amount_npr) : ""} ·{" "}
                          {formatDateTime(h.sent_at || h.created_at)}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}
        </aside>
      </div>
    </div>
  );
}
