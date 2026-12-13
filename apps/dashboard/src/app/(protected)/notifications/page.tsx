"use client";

import React, { useMemo, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  ApiError,
  apiFetch,
  type AuthStatus,
  type EnqueueNotificationsResult,
  type GlobalDncOverviewRecord,
  type MessageTemplateRecord,
  type MessagingDiagnosisRecord,
  type NotificationDetailRecord,
  type NotificationRecord,
  type ProcessQueueResult,
  type ProviderConfigRecord,
  type QueueStatusRecord,
  type SandboxInboxItemRecord,
  type TemplatePreviewResult,
  type TestSendResultRecord,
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
  StatCell,
  TableSearchInput,
} from "@/components/ui/WorkspacePrimitives";

type TabKey = "queue" | "sandbox" | "templates" | "dnc" | "channels";

const TRIGGER_ROLES = new Set(["owner_admin"]);
const MANAGE_ROLES = new Set(["owner_admin"]);

function deliveryBadgeStyle(deliveryStatus: string | null, status: string): string {
  if (deliveryStatus === "delivered" || status === "delivered") {
    return "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300";
  }
  if (deliveryStatus === "failed" || status === "failed" || status === "dead_letter") {
    return "bg-rose-500/15 text-rose-700 dark:text-rose-300";
  }
  if (deliveryStatus === "unknown" || status === "blocked") {
    return "bg-amber-500/15 text-amber-700 dark:text-amber-300";
  }
  if (status === "sent" || deliveryStatus === "sent" || deliveryStatus === "accepted") {
    return "bg-sky-500/15 text-sky-700 dark:text-sky-300";
  }
  return "bg-muted text-muted-foreground";
}

export default function NotificationsPage() {
  const qc = useQueryClient();
  const [activeTab, setActiveTab] = useState<TabKey>("queue");
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [channelFilter, setChannelFilter] = useState<string>("");
  const [selectedNotifId, setSelectedNotifId] = useState<number | null>(null);
  const [queueSearch, setQueueSearch] = useState("");
  const [queuePage, setQueuePage] = useState(1);
  const [queuePageSize, setQueuePageSize] = useState(15);
  const [sandboxSearch, setSandboxSearch] = useState("");
  const [sandboxPage, setSandboxPage] = useState(1);
  const [dncPage, setDncPage] = useState(1);
  const [optOutPage, setOptOutPage] = useState(1);
  const [bannerMsg, setBannerMsg] = useState<string | null>(null);
  const [bannerErr, setBannerErr] = useState<string | null>(null);

  const [tplStage, setTplStage] = useState("due_today");
  const [tplChannel, setTplChannel] = useState("whatsapp");
  const [tplLang, setTplLang] = useState("en");
  const [tplSubject, setTplSubject] = useState("Payment due reminder");
  const [tplContent, setTplContent] = useState(
    "Dear {customer_name}, our records show an outstanding amount of NPR {amount} for invoice(s) {invoice_reference}, with due date {due_date}. Kindly review and arrange payment. {company_name} Accounts Team",
  );
  const [candidateAiText, setCandidateAiText] = useState("");
  const [previewResult, setPreviewResult] = useState<TemplatePreviewResult | null>(null);

  const [provChannel, setProvChannel] = useState("email");
  const [provName, setProvName] = useState("smtp_email");
  const [provHost, setProvHost] = useState("");
  const [provPort, setProvPort] = useState("587");
  const [provFrom, setProvFrom] = useState("");
  const [provUsername, setProvUsername] = useState("");
  const [provSecret, setProvSecret] = useState("");

  const [testChannel, setTestChannel] = useState<"email" | "whatsapp" | "sms">("email");
  const [testRecipient, setTestRecipient] = useState("");
  const [testBody, setTestBody] = useState(
    "Namaste! This is a verified live test reminder from HisabPilot AI.",
  );
  const [testLive, setTestLive] = useState(true);
  const [testResult, setTestResult] = useState<TestSendResultRecord | null>(null);

  const { data: auth } = useQuery<AuthStatus>({
    queryKey: ["auth", "me"],
    queryFn: () => apiFetch<AuthStatus>("/auth/me"),
  });
  const canTrigger = Boolean(auth && TRIGGER_ROLES.has(auth.user.role));
  const canManage = Boolean(auth && MANAGE_ROLES.has(auth.user.role));
  const canWriteContacts = Boolean(
    auth && ["owner_admin", "accounts_manager"].includes(auth.user.role),
  );

  const dncQuery = useQuery<GlobalDncOverviewRecord>({
    queryKey: ["parties", "dnc", "global"],
    queryFn: () => apiFetch<GlobalDncOverviewRecord>("/parties/dnc?active_only=true"),
    enabled: activeTab === "dnc",
  });

  const clearDncMut = useMutation({
    mutationFn: (partyId: number) =>
      apiFetch(`/parties/${partyId}/dnc`, {
        method: "POST",
        body: JSON.stringify({
          active: false,
          channel: "all",
          reason: "Re-enabled from DNC Manager",
        }),
      }),
    onSuccess: () => {
      setBannerErr(null);
      setBannerMsg("Do-Not-Contact hold cleared.");
      void qc.invalidateQueries({ queryKey: ["parties"] });
    },
    onError: (e: Error) => setBannerErr(e instanceof ApiError ? e.message : "Failed to re-enable"),
  });

  const clearContactOptOutMut = useMutation({
    mutationFn: ({ partyId, contactId }: { partyId: number; contactId: number }) =>
      apiFetch(`/parties/${partyId}/contacts/${contactId}/suppression`, {
        method: "PATCH",
        body: JSON.stringify({
          opted_out: false,
          consent_status: "granted",
          reason: "Re-enabled from DNC Manager",
        }),
      }),
    onSuccess: () => {
      setBannerErr(null);
      setBannerMsg("Contact opt-out cleared.");
      void qc.invalidateQueries({ queryKey: ["parties"] });
    },
    onError: (e: Error) => setBannerErr(e instanceof ApiError ? e.message : "Failed to re-enable"),
  });

  const { data: queueStatus } = useQuery<QueueStatusRecord>({
    queryKey: ["notifications", "queue-status"],
    queryFn: () => apiFetch<QueueStatusRecord>("/notifications/queue-status"),
  });

  const diagQuery = useQuery<MessagingDiagnosisRecord>({
    queryKey: ["notifications", "diagnose"],
    queryFn: () => apiFetch<MessagingDiagnosisRecord>("/notifications/diagnose"),
  });

  const notifQuery = useQuery<NotificationRecord[]>({
    queryKey: ["notifications", "list", statusFilter, channelFilter],
    queryFn: () => {
      const params = new URLSearchParams();
      if (statusFilter) params.set("status", statusFilter);
      if (channelFilter) params.set("channel", channelFilter);
      const q = params.toString();
      return apiFetch<NotificationRecord[]>(`/notifications${q ? `?${q}` : ""}`);
    },
  });

  const detailQuery = useQuery<NotificationDetailRecord>({
    queryKey: ["notifications", "detail", selectedNotifId],
    queryFn: () => apiFetch<NotificationDetailRecord>(`/notifications/${selectedNotifId}`),
    enabled: selectedNotifId !== null,
  });

  const sandboxQuery = useQuery<SandboxInboxItemRecord[]>({
    queryKey: ["notifications", "sandbox-inbox"],
    queryFn: () => apiFetch<SandboxInboxItemRecord[]>("/notifications/sandbox-inbox"),
    enabled: activeTab === "sandbox",
  });

  const templatesQuery = useQuery<MessageTemplateRecord[]>({
    queryKey: ["notifications", "templates"],
    queryFn: () => apiFetch<MessageTemplateRecord[]>("/notifications/templates"),
    enabled: activeTab === "templates",
  });

  const providersQuery = useQuery<ProviderConfigRecord[]>({
    queryKey: ["notifications", "providers"],
    queryFn: () => apiFetch<ProviderConfigRecord[]>("/notifications/providers"),
    enabled: activeTab === "channels",
  });

  const invalidateAll = () => {
    void qc.invalidateQueries({ queryKey: ["notifications"] });
  };

  const enqueueMut = useMutation({
    mutationFn: () =>
      apiFetch<EnqueueNotificationsResult>("/notifications/enqueue", { method: "POST" }),
    onSuccess: (res) => {
      setBannerErr(null);
      setBannerMsg(
        `Evaluated ${res.evaluated_count} account(s): ${res.enqueued_queued_count} queued, ${res.enqueued_approval_count} sent to approval, ${res.skipped_duplicate_count} duplicate(s) skipped (${res.consolidated_parties_count} consolidated).`,
      );
      invalidateAll();
    },
    onError: (e: Error) => {
      setBannerErr(e instanceof ApiError ? e.message : "Failed to queue reminders");
    },
  });

  const processMut = useMutation({
    mutationFn: () =>
      apiFetch<ProcessQueueResult>("/notifications/process-queue", { method: "POST" }),
    onSuccess: (res) => {
      setBannerErr(null);
      if (res.queue_paused) {
        setBannerMsg("Queue is currently paused; no messages were dispatched.");
      } else {
        setBannerMsg(
          `Processed ${res.claimed_count} reminder(s): ${res.sent_count} recorded/sent, ${res.blocked_count} blocked at send check, ${res.retried_count} scheduled for retry, ${res.dead_letter_count} dead-lettered.`,
        );
      }
      invalidateAll();
    },
    onError: (e: Error) => {
      setBannerErr(e instanceof ApiError ? e.message : "Failed to process queue");
    },
  });

  const pauseToggleMut = useMutation({
    mutationFn: (pause: boolean) =>
      apiFetch<{ queue_paused: boolean }>(
        `/notifications/queue/${pause ? "pause" : "resume"}`,
        { method: "POST" },
      ),
    onSuccess: (res) => {
      setBannerErr(null);
      setBannerMsg(res.queue_paused ? "Reminder queue paused." : "Reminder queue resumed.");
      invalidateAll();
    },
    onError: (e: Error) => {
      setBannerErr(e instanceof ApiError ? e.message : "Unable to change queue pause state");
    },
  });

  const retryMut = useMutation({
    mutationFn: (id: number) =>
      apiFetch<NotificationRecord>(`/notifications/${id}/retry`, { method: "POST" }),
    onSuccess: (res) => {
      setBannerErr(null);
      setBannerMsg(`Reminder #${res.id} re-queued with elevated priority.`);
      invalidateAll();
    },
    onError: (e: Error) => {
      setBannerErr(e instanceof ApiError ? e.message : "Retry failed");
    },
  });

  const cancelMut = useMutation({
    mutationFn: (id: number) =>
      apiFetch<NotificationRecord>(`/notifications/${id}/cancel`, { method: "POST" }),
    onSuccess: (res) => {
      setBannerErr(null);
      setBannerMsg(`Reminder #${res.id} cancelled.`);
      invalidateAll();
    },
    onError: (e: Error) => {
      setBannerErr(e instanceof ApiError ? e.message : "Cancel failed");
    },
  });

  const createTplMut = useMutation({
    mutationFn: () =>
      apiFetch<MessageTemplateRecord>("/notifications/templates", {
        method: "POST",
        body: JSON.stringify({
          channel: tplChannel,
          language: tplLang,
          stage: tplStage,
          subject: tplSubject || null,
          content: tplContent,
          approve_immediately: true,
        }),
      }),
    onSuccess: (res) => {
      setBannerErr(null);
      setBannerMsg(
        `Saved approved template v${res.version} (${formatStage(res.stage)} / ${formatChannel(res.channel)} / ${res.language.toUpperCase()}).`,
      );
      invalidateAll();
    },
    onError: (e: Error) => {
      setBannerErr(e instanceof ApiError ? e.message : "Template validation failed");
    },
  });

  const previewMut = useMutation({
    mutationFn: () =>
      apiFetch<TemplatePreviewResult>("/notifications/templates/preview", {
        method: "POST",
        body: JSON.stringify({
          channel: tplChannel,
          language: tplLang,
          stage: tplStage,
          use_ai_draft: Boolean(candidateAiText.trim()),
          candidate_ai_text: candidateAiText.trim() || null,
          facts: {
            company_name: auth?.user.company_name || "Himalayan Wholesale Traders Pvt. Ltd.",
            customer_name: "Everest Mart Pokhara",
            amount_npr: "25000.00",
            currency: "NPR",
            invoice_refs: ["INV-2026-001", "INV-2026-002"],
            due_date: "2026-12-06",
            stage: tplStage,
            language: tplLang,
            tone: "polite_clear",
          },
        }),
      }),
    onSuccess: (res) => {
      setBannerErr(null);
      setPreviewResult(res);
    },
    onError: (e: Error) => {
      setBannerErr(e instanceof ApiError ? e.message : "Preview failed");
    },
  });

  const saveProviderMut = useMutation({
    mutationFn: () =>
      apiFetch<ProviderConfigRecord>("/notifications/providers", {
        method: "PUT",
        body: JSON.stringify({
          channel: provChannel,
          provider_name: provName,
          is_active: true,
          public_config:
            provChannel === "email"
              ? {
                  host: provHost,
                  port: Number(provPort) || 587,
                  from_email: provFrom,
                  username: provUsername || provFrom,
                  use_tls: true,
                }
              : {
                  endpoint_url: provHost,
                  sender_id: provFrom,
                  phone_number_id: provFrom,
                  account_sid: provUsername,
                },
          secret_config: provSecret ? { api_token: provSecret, password: provSecret } : {},
        }),
      }),
    onSuccess: (res) => {
      setBannerErr(null);
      setProvSecret("");
      setBannerMsg(`Saved encrypted provider settings for ${formatChannel(res.channel)} (${res.provider_name}).`);
      invalidateAll();
    },
    onError: (e: Error) => {
      setBannerErr(e instanceof ApiError ? e.message : "Failed to save provider config");
    },
  });

  const testSendMut = useMutation({
    mutationFn: () =>
      apiFetch<TestSendResultRecord>("/notifications/test-send", {
        method: "POST",
        body: JSON.stringify({
          channel: testChannel,
          recipient: testRecipient,
          message: testBody,
          use_live_provider: testLive,
        }),
      }),
    onSuccess: (res) => {
      setBannerErr(null);
      setTestResult(res);
      setBannerMsg(
        `Test ${res.channel.toUpperCase()} (${res.provider_name}) status: ${res.delivery_status.toUpperCase()}` +
          (res.provider_reference ? ` · Ref: ${res.provider_reference}` : ""),
      );
      invalidateAll();
    },
    onError: (e: Error) => {
      setBannerErr(e instanceof ApiError ? e.message : "Test send failed");
    },
  });

  const notifications = useMemo(() => notifQuery.data ?? [], [notifQuery.data]);
  const filteredQueue = useMemo(() => {
    const term = queueSearch.trim().toLowerCase();
    if (!term) return notifications;
    return notifications.filter(
      (n) =>
        (n.party_name || "").toLowerCase().includes(term) ||
        n.invoice_refs_json.some((inv) => inv.toLowerCase().includes(term)) ||
        n.stage.toLowerCase().includes(term),
    );
  }, [notifications, queueSearch]);
  const pagedQueue = useMemo(
    () => paginateSlice(filteredQueue, queuePage, queuePageSize),
    [filteredQueue, queuePage, queuePageSize],
  );

  const filteredSandbox = useMemo(() => {
    const items = sandboxQuery.data ?? [];
    const term = sandboxSearch.trim().toLowerCase();
    if (!term) return items;
    return items.filter(
      (item) =>
        (item.party_name || "").toLowerCase().includes(term) ||
        item.recipient.toLowerCase().includes(term) ||
        item.invoice_refs.some((inv) => inv.toLowerCase().includes(term)),
    );
  }, [sandboxQuery.data, sandboxSearch]);
  const pagedSandbox = useMemo(() => paginateSlice(filteredSandbox, sandboxPage, 12), [filteredSandbox, sandboxPage]);
  const pagedDnc = useMemo(
    () => paginateSlice(dncQuery.data?.dnc_holds ?? [], dncPage, 10),
    [dncQuery.data?.dnc_holds, dncPage],
  );
  const pagedOptOuts = useMemo(
    () => paginateSlice(dncQuery.data?.opted_out_contacts ?? [], optOutPage, 10),
    [dncQuery.data?.opted_out_contacts, optOutPage],
  );
  const counts = queueStatus?.counts_by_status ?? {};

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Outbound Collections Orchestrator"
        title="Reminders & Messaging Queue"
        subtitle="Safe idempotent dispatch, consolidated party reminders, EN/NE approved templates, and delivery tracking."
        actions={
          canTrigger && (
            <>
              <button
                type="button"
                onClick={() => enqueueMut.mutate()}
                disabled={enqueueMut.isPending}
                className="khata-btn-outline"
              >
                {enqueueMut.isPending ? "Evaluating..." : "Evaluate & Queue Reminders"}
              </button>
              <button
                type="button"
                onClick={() => processMut.mutate()}
                disabled={processMut.isPending || !queueStatus || queueStatus.queue_paused}
                className="khata-btn-primary"
              >
                {processMut.isPending ? "Processing..." : "Process Queue Now"}
              </button>
              {canManage && (
                <button
                  type="button"
                  onClick={() => pauseToggleMut.mutate(!queueStatus?.queue_paused)}
                  disabled={pauseToggleMut.isPending}
                  className="khata-btn-outline"
                >
                  {queueStatus?.queue_paused ? "Resume Queue" : "Pause Queue"}
                </button>
              )}
            </>
          )
        }
      />

      {bannerMsg && <NoticeBar tone="success">{bannerMsg}</NoticeBar>}
      {bannerErr && <NoticeBar tone="danger">{bannerErr}</NoticeBar>}

      <section className="khata-strip grid-cols-1 sm:grid-cols-2 lg:grid-cols-5">
        <StatCell
          label="Effective Send Mode"
          value={
            <span className="text-sm font-bold">
              {queueStatus?.effective_send_mode === "live"
                ? "Live Sending"
                : queueStatus?.effective_send_mode === "sandbox"
                  ? "Sandbox (Local Inbox)"
                  : "Dry Run"}
            </span>
          }
          subtext={
            !queueStatus
              ? "Checking queue..."
              : queueStatus.queue_paused
                ? "Queue PAUSED"
                : "Queue active"
          }
          tone={queueStatus?.effective_send_mode === "live" ? "success" : "warning"}
        />
        <StatCell
          label="Queued / Ready"
          value={((counts.queued ?? 0) + (counts.approved ?? 0)).toLocaleString("en-IN")}
          tone="primary"
        />
        <StatCell label="Needs Approval" value={(counts.awaiting_approval ?? 0).toLocaleString("en-IN")} />
        <StatCell
          label="Sent / Delivered"
          value={((counts.sent ?? 0) + (counts.delivered ?? 0)).toLocaleString("en-IN")}
          tone="success"
        />
        <StatCell
          label="Blocked / Failed / DLQ"
          value={(
            (counts.blocked ?? 0) +
            (counts.failed ?? 0) +
            (counts.dead_letter ?? 0)
          ).toLocaleString("en-IN")}
          tone="warning"
        />
      </section>

      {(diagQuery.data?.blockers.length ?? 0) > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-500/35 bg-amber-500/10 px-4 py-2.5 text-xs">
          <div className="space-y-0.5">
            <div className="font-semibold text-foreground">
              Delivery Check ({diagQuery.data?.blockers.length} item(s) blocking live sends):
            </div>
            <div className="text-muted-foreground">
              {diagQuery.data?.blockers.map((b) => b.title_en).join(" · ")}
            </div>
          </div>
          <button
            type="button"
            onClick={() => setActiveTab("channels")}
            className="rounded-md border border-border bg-card px-2.5 py-1 font-semibold hover:border-primary hover:text-primary"
          >
            Inspect &amp; Test Channels
          </button>
        </div>
      )}

      <div className="inline-flex flex-wrap rounded-md border border-border bg-surface-subtle p-1">
        {(
          [
            ["queue", "Queue & History"],
            ["sandbox", "Sandbox Inbox"],
            ["templates", "EN / NE Templates & AI Guardrails"],
            ["dnc", "Do-Not-Contact & Opt-Outs"],
            ["channels", "Channels & AI Settings"],
          ] as [TabKey, string][]
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            onClick={() => setActiveTab(key)}
            className={`rounded px-3.5 py-1.5 text-xs font-semibold transition-colors ${
              activeTab === key
                ? "bg-card text-foreground shadow-sm"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {activeTab === "queue" && (
        <div className="grid gap-4 lg:grid-cols-3">
          <div className="space-y-3 lg:col-span-2">
            <div className="flex flex-wrap items-center gap-2">
              <TableSearchInput
                value={queueSearch}
                onChange={(v) => {
                  setQueueSearch(v);
                  setQueuePage(1);
                }}
                placeholder="Search customer or invoice ref..."
                ariaLabel="Search reminder queue"
              />
              <select
                value={statusFilter}
                onChange={(e) => {
                  setStatusFilter(e.target.value);
                  setQueuePage(1);
                }}
                className="rounded-md border border-border bg-card px-2.5 py-1.5 text-xs"
              >
                <option value="">All Statuses</option>
                <option value="queued">Queued</option>
                <option value="awaiting_approval">Needs Approval</option>
                <option value="sent">Sent</option>
                <option value="delivered">Delivered</option>
                <option value="blocked">Blocked</option>
                <option value="failed">Failed</option>
                <option value="dead_letter">Dead Letter</option>
                <option value="cancelled">Cancelled</option>
              </select>
              <select
                value={channelFilter}
                onChange={(e) => {
                  setChannelFilter(e.target.value);
                  setQueuePage(1);
                }}
                className="rounded-md border border-border bg-card px-2.5 py-1.5 text-xs"
              >
                <option value="">All Channels</option>
                <option value="whatsapp">WhatsApp</option>
                <option value="sms">SMS</option>
                <option value="email">Email</option>
              </select>
            </div>

            <div className="khata-sheet overflow-hidden">
              <div className="khata-table-viewport">
              <table className="khata-table khata-table-compact text-xs">
                <thead>
                  <tr>
                    <th>Customer &amp; Invoices</th>
                    <th>Stage &amp; Channel</th>
                    <th className="text-right">Amount</th>
                    <th>Status / Delivery</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {pagedQueue.items.length === 0 ? (
                    <tr>
                      <td colSpan={5} className="px-3 py-6 text-center text-muted-foreground">
                        No reminders matched your filter. Click &quot;Evaluate &amp; Queue Reminders&quot; to prepare policy-eligible reminders.
                      </td>
                    </tr>
                  ) : (
                    pagedQueue.items.map((n) => (
                      <tr
                        key={n.id}
                        onClick={() => setSelectedNotifId(n.id)}
                        className={`cursor-pointer hover:bg-muted/40 ${
                          selectedNotifId === n.id ? "bg-muted/60" : ""
                        }`}
                      >
                        <td className="px-3 py-2">
                          <div className="font-medium">{n.party_name || `Party #${n.party_id}`}</div>
                          <div className="text-[11px] text-muted-foreground">
                            {n.invoice_refs_json.join(", ")}
                            {n.is_consolidated && (
                              <span className="ml-1.5 rounded bg-primary/15 px-1.5 py-0.5 text-[10px] font-medium text-primary">
                                Consolidated
                              </span>
                            )}
                          </div>
                        </td>
                        <td className="px-3 py-2">
                          <div>{formatStage(n.stage)}</div>
                          <div className="text-[11px] text-muted-foreground">
                            {formatChannel(n.channel)} ({n.language.toUpperCase()})
                          </div>
                        </td>
                        <td className="px-3 py-2 text-right font-medium tabular-nums">
                          {n.amount_npr_snapshot ? formatNpr(n.amount_npr_snapshot) : "—"}
                        </td>
                        <td className="px-3 py-2">
                          <span
                            className={`inline-block rounded-full px-2 py-0.5 text-[11px] font-medium ${deliveryBadgeStyle(
                              n.delivery_status,
                              n.status,
                            )}`}
                          >
                            {formatStatus(n.status)}
                          </span>
                          {n.delivery_status && (
                            <div className="mt-0.5 text-[10px] text-muted-foreground">
                              Delivery: {formatStatus(n.delivery_status)}
                            </div>
                          )}
                        </td>
                        <td className="px-3 py-2" onClick={(e) => e.stopPropagation()}>
                          <div className="flex gap-1">
                            {canTrigger &&
                              ["failed", "dead_letter", "blocked"].includes(n.status) && (
                                <button
                                  type="button"
                                  onClick={() => retryMut.mutate(n.id)}
                                  className="rounded border border-border px-2 py-0.5 text-[11px] hover:bg-muted"
                                >
                                  Retry
                                </button>
                              )}
                            {canTrigger &&
                              ["queued", "awaiting_approval", "approved"].includes(n.status) && (
                                <button
                                  type="button"
                                  onClick={() => cancelMut.mutate(n.id)}
                                  className="rounded border border-border px-2 py-0.5 text-[11px] text-destructive hover:bg-destructive/10"
                                >
                                  Cancel
                                </button>
                              )}
                          </div>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
              </div>
              <DataTablePagination
                page={pagedQueue.currentPage}
                totalPages={pagedQueue.totalPages}
                total={pagedQueue.total}
                pageSize={queuePageSize}
                onPageChange={setQueuePage}
                onPageSizeChange={(n) => {
                  setQueuePageSize(n);
                  setQueuePage(1);
                }}
                itemLabel="reminders"
              />
            </div>
          </div>

          <div className="rounded-lg border border-border bg-card p-4">
            <h2 className="text-sm font-semibold">Message Snapshot &amp; Delivery Trail</h2>
            {!selectedNotifId || !detailQuery.data ? (
              <p className="mt-2 text-xs text-muted-foreground">
                Select any reminder row to inspect its frozen message text, recipient, and provider delivery events.
              </p>
            ) : (
              <div className="mt-3 space-y-3 text-xs">
                <div>
                  <span className="text-muted-foreground">Recipient:</span>{" "}
                  <span className="font-medium">{detailQuery.data.recipient || "—"}</span>
                </div>
                {detailQuery.data.subject_snapshot && (
                  <div>
                    <span className="text-muted-foreground">Subject:</span>{" "}
                    <span className="font-medium">{detailQuery.data.subject_snapshot}</span>
                  </div>
                )}
                <div className="whitespace-pre-wrap rounded border border-border bg-muted/40 p-2.5">
                  {detailQuery.data.content_snapshot}
                </div>
                <div className="grid grid-cols-2 gap-2 text-[11px] text-muted-foreground">
                  <div>Due Date: {formatShortDate(detailQuery.data.due_date_snapshot)}</div>
                  <div>AI Assisted: {detailQuery.data.ai_used ? "Yes" : "No (Fixed Template)"}</div>
                  <div>Retries: {detailQuery.data.retry_count}</div>
                  <div>Provider Ref: {detailQuery.data.provider_reference || "—"}</div>
                </div>
                {detailQuery.data.failure_reason && (
                  <div className="rounded border border-amber-500/40 bg-amber-500/10 p-2 text-[11px] text-amber-700 dark:text-amber-300">
                    Reason: {detailQuery.data.failure_reason}
                  </div>
                )}
                <div className="space-y-1.5 border-t border-border pt-2">
                  <div className="font-medium">Delivery Events</div>
                  {detailQuery.data.delivery_events.length === 0 ? (
                    <p className="text-[11px] text-muted-foreground">No dispatch events recorded yet.</p>
                  ) : (
                    detailQuery.data.delivery_events.map((ev) => (
                      <div key={ev.id} className="rounded border border-border p-2 text-[11px]">
                        <div className="flex justify-between font-medium">
                          <span>{formatStatus(ev.event_status)}</span>
                          <span className="text-muted-foreground">{ev.provider_name}</span>
                        </div>
                        <div className="text-muted-foreground">{formatDateTime(ev.occurred_at)}</div>
                      </div>
                    ))
                  )}
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {activeTab === "sandbox" && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs text-muted-foreground">
              Local Sandbox &amp; Dry-Run Outbox — every rendered message is captured here with zero external network traffic.
            </p>
            <TableSearchInput
              value={sandboxSearch}
              onChange={(v) => {
                setSandboxSearch(v);
                setSandboxPage(1);
              }}
              placeholder="Search sandbox recipient, party, or invoice..."
              ariaLabel="Search sandbox inbox"
            />
          </div>
          <div className="grid gap-3 md:grid-cols-2">
            {pagedSandbox.items.length === 0 ? (
              <div className="col-span-2 rounded-lg border border-border bg-card p-6 text-center text-xs text-muted-foreground">
                Sandbox inbox is empty. Queue and process reminders in Dry-Run or Sandbox mode to inspect messages here.
              </div>
            ) : (
              pagedSandbox.items.map((item) => (
                <div key={item.delivery_event_id} className="rounded-lg border border-border bg-card p-4 text-xs">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="font-semibold">{item.party_name || `Party #${item.party_id}`}</div>
                      <div className="text-[11px] text-muted-foreground">
                        To: {item.recipient} · {formatChannel(item.channel)} · {formatStage(item.stage)}
                      </div>
                    </div>
                    <span className="rounded-full bg-sky-500/15 px-2 py-0.5 text-[10px] font-medium text-sky-700 dark:text-sky-300">
                      {formatStatus(item.event_status)}
                    </span>
                  </div>
                  {item.subject && <div className="mt-2 font-medium">{item.subject}</div>}
                  <p className="mt-1.5 whitespace-pre-wrap rounded bg-muted/40 p-2.5 text-xs">{item.body}</p>
                  <div className="mt-2 flex flex-wrap justify-between text-[11px] text-muted-foreground">
                    <span>Invoices: {item.invoice_refs.join(", ")}</span>
                    <span>{item.amount_npr ? formatNpr(item.amount_npr) : ""}</span>
                  </div>
                  <div className="mt-1 text-[10px] text-muted-foreground">
                    Ref: {item.provider_reference || "—"} · {formatDateTime(item.occurred_at)}
                  </div>
                </div>
              ))
            )}
          </div>
          {pagedSandbox.total > 12 && (
            <div className="khata-sheet overflow-hidden">
              <DataTablePagination
                page={pagedSandbox.currentPage}
                totalPages={pagedSandbox.totalPages}
                total={pagedSandbox.total}
                pageSize={12}
                onPageChange={setSandboxPage}
                itemLabel="messages"
              />
            </div>
          )}
        </div>
      )}

      {activeTab === "templates" && (
        <div className="grid gap-4 lg:grid-cols-2">
          <div className="space-y-3">
            <h2 className="text-sm font-semibold">Approved EN &amp; NE Templates</h2>
            <div className="max-h-[540px] space-y-2 overflow-y-auto pr-1">
              {(templatesQuery.data ?? []).map((tpl) => (
                <div key={tpl.id} className="rounded-lg border border-border bg-card p-3 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold">
                      {formatStage(tpl.stage)} · {formatChannel(tpl.channel)} · {tpl.language.toUpperCase()} (v{tpl.version})
                    </span>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                        tpl.is_approved
                          ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
                          : "bg-amber-500/15 text-amber-700 dark:text-amber-300"
                      }`}
                    >
                      {tpl.is_approved ? "Approved" : "Pending"}
                    </span>
                  </div>
                  {tpl.subject && <div className="mt-1 text-[11px] font-medium">Subject: {tpl.subject}</div>}
                  <p className="mt-1 whitespace-pre-wrap text-[11px] text-muted-foreground">
                    {tpl.approved_content}
                  </p>
                </div>
              ))}
            </div>
          </div>

          <div className="space-y-3 rounded-lg border border-border bg-card p-4 text-xs">
            <h2 className="text-sm font-semibold">Create Version &amp; Test AI Grounding Guardrails</h2>
            <div className="grid grid-cols-3 gap-2">
              <select
                value={tplStage}
                onChange={(e) => setTplStage(e.target.value)}
                className="rounded border border-border bg-background px-2 py-1.5"
              >
                <option value="pre_due">Pre-Due</option>
                <option value="due_today">Due Today</option>
                <option value="overdue_1">Overdue 1</option>
                <option value="overdue_2">Overdue 2</option>
                <option value="final_notice">Final Notice</option>
              </select>
              <select
                value={tplChannel}
                onChange={(e) => setTplChannel(e.target.value)}
                className="rounded border border-border bg-background px-2 py-1.5"
              >
                <option value="whatsapp">WhatsApp</option>
                <option value="sms">SMS</option>
                <option value="email">Email</option>
              </select>
              <select
                value={tplLang}
                onChange={(e) => setTplLang(e.target.value)}
                className="rounded border border-border bg-background px-2 py-1.5"
              >
                <option value="en">English</option>
                <option value="ne">Nepali</option>
              </select>
            </div>

            <input
              type="text"
              value={tplSubject}
              onChange={(e) => setTplSubject(e.target.value)}
              placeholder="Subject (optional for SMS)"
              className="w-full rounded border border-border bg-background px-2.5 py-1.5"
            />
            <textarea
              rows={4}
              value={tplContent}
              onChange={(e) => setTplContent(e.target.value)}
              className="w-full rounded border border-border bg-background p-2.5"
            />
            <p className="text-[11px] text-muted-foreground">
              Required placeholders: {"{customer_name}"}, {"{amount}"}, {"{invoice_reference}"}, {"{due_date}"}, {"{company_name}"}
            </p>

            <div className="space-y-1 border-t border-border pt-2">
              <label className="block font-medium">
                Optional Adversarial AI Draft Test (validates grounding &amp; banned phrases)
              </label>
              <textarea
                rows={2}
                value={candidateAiText}
                onChange={(e) => setCandidateAiText(e.target.value)}
                placeholder="Paste any AI wording here to test if the guardrail accepts or rejects it..."
                className="w-full rounded border border-border bg-background p-2"
              />
            </div>

            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => previewMut.mutate()}
                disabled={previewMut.isPending}
                className="rounded-md border border-border px-3 py-1.5 font-medium hover:bg-muted"
              >
                {previewMut.isPending ? "Validating..." : "Preview & Validate"}
              </button>
              {canManage && (
                <button
                  type="button"
                  onClick={() => createTplMut.mutate()}
                  disabled={createTplMut.isPending}
                  className="rounded-md bg-primary px-3 py-1.5 font-medium text-primary-foreground hover:opacity-90"
                >
                  {createTplMut.isPending ? "Saving..." : "Save Approved Version"}
                </button>
              )}
            </div>

            {previewResult && (
              <div className="space-y-2 rounded border border-border bg-muted/30 p-3">
                <div className="flex items-center justify-between">
                  <span className="font-medium">
                    Guardrail Status: {previewResult.validation.is_valid ? "Passed" : "Rejected (Fallback Applied)"}
                  </span>
                  <span className="text-[11px] text-muted-foreground">
                    AI Flag: {previewResult.ai_enabled_effective ? "Enabled" : "Disabled"}
                  </span>
                </div>
                {previewResult.validation.errors.length > 0 && (
                  <ul className="list-disc pl-4 text-[11px] text-destructive">
                    {previewResult.validation.errors.map((err, i) => (
                      <li key={i}>{err}</li>
                    ))}
                  </ul>
                )}
                <div className="whitespace-pre-wrap rounded bg-card p-2 text-xs">
                  {previewResult.rendered_text}
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {activeTab === "dnc" && (
        <div className="grid gap-5 lg:grid-cols-2">
          <section className="khata-sheet overflow-hidden">
            <div className="border-b border-border px-5 py-3.5">
              <h2 className="text-sm font-bold tracking-tight">
                Active Party Do-Not-Contact Holds ({dncQuery.data?.dnc_holds.length ?? 0})
              </h2>
              <p className="text-xs text-muted-foreground">
                Parties on DNC never enter the outbound queue. Only authorised managers/owners may re-enable.
              </p>
            </div>
            <div className="khata-table-viewport">
            <table className="khata-table khata-table-compact">
              <thead>
                <tr>
                  <th>Customer</th>
                  <th>Channel &amp; Reason</th>
                  <th>Review Date</th>
                  {canWriteContacts && <th className="text-right">Action</th>}
                </tr>
              </thead>
              <tbody>
                {pagedDnc.items.length === 0 ? (
                  <tr>
                    <td colSpan={canWriteContacts ? 4 : 3} className="py-8 text-center text-xs text-muted-foreground">
                      No active party-level DNC holds.
                    </td>
                  </tr>
                ) : (
                  pagedDnc.items.map((h) => (
                    <tr key={h.id}>
                      <td>
                        <Link
                          href={`/parties?party_id=${h.party_id}`}
                          className="font-semibold text-foreground hover:text-primary hover:underline"
                        >
                          {h.party_name}
                        </Link>
                        <div className="font-mono text-[11px] text-muted-foreground">
                          {h.busy_party_code}
                        </div>
                      </td>
                      <td className="text-xs">
                        <div className="font-medium uppercase">{h.channel}</div>
                        <div className="text-muted-foreground">{h.reason}</div>
                      </td>
                      <td className="font-mono text-xs">{formatShortDate(h.review_date)}</td>
                      {canWriteContacts && (
                        <td className="text-right">
                          <button
                            type="button"
                            onClick={() => clearDncMut.mutate(h.party_id)}
                            disabled={clearDncMut.isPending}
                            className="khata-btn-outline py-1 text-[11px]"
                          >
                            Re-enable
                          </button>
                        </td>
                      )}
                    </tr>
                  ))
                )}
              </tbody>
            </table>
            </div>
            <DataTablePagination
              page={pagedDnc.currentPage}
              totalPages={pagedDnc.totalPages}
              total={pagedDnc.total}
              pageSize={10}
              onPageChange={setDncPage}
              itemLabel="holds"
            />
          </section>

          <section className="khata-sheet overflow-hidden">
            <div className="border-b border-border px-5 py-3.5">
              <h2 className="text-sm font-bold tracking-tight">
                Opted-Out Contacts ({dncQuery.data?.opted_out_contacts.length ?? 0})
              </h2>
              <p className="text-xs text-muted-foreground">
                Individual phone numbers and emails suppressed by customer opt-out or invalid contact flags.
              </p>
            </div>
            <div className="khata-table-viewport">
            <table className="khata-table khata-table-compact">
              <thead>
                <tr>
                  <th>Party &amp; Contact</th>
                  <th>Destination</th>
                  <th>Consent</th>
                  {canWriteContacts && <th className="text-right">Action</th>}
                </tr>
              </thead>
              <tbody>
                {pagedOptOuts.items.length === 0 ? (
                  <tr>
                    <td colSpan={canWriteContacts ? 4 : 3} className="py-8 text-center text-xs text-muted-foreground">
                      No opted-out contacts recorded.
                    </td>
                  </tr>
                ) : (
                  pagedOptOuts.items.map((c) => (
                    <tr key={c.contact_id}>
                      <td>
                        <Link
                          href={`/parties?party_id=${c.party_id}`}
                          className="font-semibold text-foreground hover:text-primary hover:underline"
                        >
                          {c.party_name}
                        </Link>
                        <div className="text-xs text-muted-foreground">
                          {c.contact_name || c.busy_party_code}
                        </div>
                      </td>
                      <td className="font-mono text-xs">{c.phone_e164 || c.email || "—"}</td>
                      <td className="text-xs capitalize">{c.consent_status}</td>
                      {canWriteContacts && (
                        <td className="text-right">
                          <button
                            type="button"
                            onClick={() =>
                              clearContactOptOutMut.mutate({
                                partyId: c.party_id,
                                contactId: c.contact_id,
                              })
                            }
                            disabled={clearContactOptOutMut.isPending}
                            className="khata-btn-outline py-1 text-[11px]"
                          >
                            Re-enable
                          </button>
                        </td>
                      )}
                    </tr>
                  ))
                )}
              </tbody>
            </table>
            </div>
            <DataTablePagination
              page={pagedOptOuts.currentPage}
              totalPages={pagedOptOuts.totalPages}
              total={pagedOptOuts.total}
              pageSize={10}
              onPageChange={setOptOutPage}
              itemLabel="contacts"
            />
          </section>
        </div>
      )}

      {activeTab === "channels" && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <div className="space-y-3 rounded-lg border border-border bg-card p-4 text-xs">
            <h2 className="text-sm font-semibold">Live Delivery Diagnostics &amp; Blockers</h2>
            <p className="text-muted-foreground">
              Current time: {diagQuery.data?.local_time_str ?? "—"} ({diagQuery.data?.timezone ?? "Asia/Kathmandu"}) · Mode:{" "}
              <span className="font-semibold uppercase text-foreground">
                {diagQuery.data?.effective_send_mode ?? "dry_run"}
              </span>
            </p>
            {(diagQuery.data?.blockers ?? []).length === 0 ? (
              <div className="rounded border border-emerald-500/30 bg-emerald-500/10 p-2.5 text-emerald-700 dark:text-emerald-300">
                All checks passed — queue is ready for message delivery.
              </div>
            ) : (
              <div className="space-y-2">
                {(diagQuery.data?.blockers ?? []).map((b) => (
                  <div
                    key={b.code}
                    className="rounded border border-amber-500/30 bg-amber-500/10 p-2.5"
                  >
                    <div className="font-semibold text-foreground">{b.title_en}</div>
                    <div className="text-[11px] text-muted-foreground">{b.detail_en}</div>
                    <div className="mt-0.5 text-[11px] text-foreground/80">{b.detail_ne}</div>
                  </div>
                ))}
              </div>
            )}

            <h3 className="pt-2 text-xs font-semibold">Configured Channel Providers</h3>
            {(providersQuery.data ?? []).length === 0 ? (
              <p className="text-muted-foreground">
                No external credentials saved yet. Configure Gmail/SES SMTP, Meta WhatsApp Cloud API, or SparrowSMS/AakashSMS on the right to send real external messages.
              </p>
            ) : (
              <div className="space-y-2">
                {(providersQuery.data ?? []).map((p) => (
                  <div key={`${p.channel}-${p.provider_name}`} className="rounded border border-border p-2.5">
                    <div className="flex justify-between font-medium">
                      <span>
                        {formatChannel(p.channel)} · {p.provider_name}
                      </span>
                      <span>{p.has_secret ? "Secret Encrypted" : "No Secret"}</span>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="space-y-4">
            {canManage && (
              <div className="space-y-3 rounded-lg border border-border bg-card p-4 text-xs">
                <h2 className="text-sm font-semibold">Configure Real Channel Provider (Encrypted)</h2>
                <div className="grid grid-cols-2 gap-2">
                  <select
                    value={provChannel}
                    onChange={(e) => {
                      const ch = e.target.value;
                      setProvChannel(ch);
                      setProvName(
                        ch === "email"
                          ? "smtp_email"
                          : ch === "sms"
                            ? "sparrow_sms"
                            : "meta_whatsapp",
                      );
                    }}
                    className="rounded border border-border bg-background px-2 py-1.5"
                  >
                    <option value="email">Email (SMTP / Gmail / SES)</option>
                    <option value="whatsapp">WhatsApp Business (Meta Cloud / BSP)</option>
                    <option value="sms">SMS Gateway (Sparrow / Aakash / Twilio)</option>
                  </select>
                  <select
                    value={provName}
                    onChange={(e) => setProvName(e.target.value)}
                    className="rounded border border-border bg-background px-2 py-1.5"
                  >
                    {provChannel === "email" && <option value="smtp_email">smtp_email (SMTP / STARTTLS)</option>}
                    {provChannel === "whatsapp" && (
                      <>
                        <option value="meta_whatsapp">meta_whatsapp (Meta Cloud API)</option>
                        <option value="twilio_whatsapp">twilio_whatsapp (Twilio)</option>
                        <option value="whatsapp_business">whatsapp_business (Generic JSON)</option>
                      </>
                    )}
                    {provChannel === "sms" && (
                      <>
                        <option value="sparrow_sms">sparrow_sms (Nepal v2)</option>
                        <option value="aakash_sms">aakash_sms (Nepal)</option>
                        <option value="twilio_sms">twilio_sms (Twilio)</option>
                        <option value="sms_gateway">sms_gateway (Generic JSON)</option>
                      </>
                    )}
                  </select>
                </div>
                <input
                  type="text"
                  value={provHost}
                  onChange={(e) => setProvHost(e.target.value)}
                  placeholder={
                    provChannel === "email"
                      ? "SMTP Host (e.g. smtp.gmail.com or email-smtp.ap-south-1.amazonaws.com)"
                      : provName === "meta_whatsapp"
                        ? "https://graph.facebook.com/v21.0/<PHONE_NUMBER_ID>/messages"
                        : provName === "sparrow_sms"
                          ? "https://api.sparrowsms.com/v2/sms/"
                          : "Gateway Endpoint URL (https://...)"
                  }
                  className="w-full rounded border border-border bg-background px-2.5 py-1.5"
                />
                <div className="grid grid-cols-2 gap-2">
                  <input
                    type="text"
                    value={provFrom}
                    onChange={(e) => setProvFrom(e.target.value)}
                    placeholder={
                      provChannel === "email"
                        ? "From Email (e.g. accounts@company.com)"
                        : "Sender ID / Phone Number ID"
                    }
                    className="rounded border border-border bg-background px-2 py-1.5"
                  />
                  {provChannel === "email" ? (
                    <input
                      type="text"
                      value={provPort}
                      onChange={(e) => setProvPort(e.target.value)}
                      placeholder="SMTP Port (587)"
                      className="rounded border border-border bg-background px-2 py-1.5"
                    />
                  ) : (
                    <input
                      type="text"
                      value={provUsername}
                      onChange={(e) => setProvUsername(e.target.value)}
                      placeholder="Account SID (Twilio only, optional)"
                      className="rounded border border-border bg-background px-2 py-1.5"
                    />
                  )}
                </div>
                {provChannel === "email" && (
                  <input
                    type="text"
                    value={provUsername}
                    onChange={(e) => setProvUsername(e.target.value)}
                    placeholder="SMTP Username (defaults to From Email; set IAM key for SES)"
                    className="w-full rounded border border-border bg-background px-2.5 py-1.5"
                  />
                )}
                <input
                  type="password"
                  value={provSecret}
                  onChange={(e) => setProvSecret(e.target.value)}
                  placeholder="API Token / App Password / Auth Token (encrypted with Fernet)"
                  className="w-full rounded border border-border bg-background px-2.5 py-1.5"
                />
                <button
                  type="button"
                  onClick={() => saveProviderMut.mutate()}
                  disabled={saveProviderMut.isPending}
                  className="rounded-md bg-primary px-3 py-1.5 font-medium text-primary-foreground hover:opacity-90"
                >
                  {saveProviderMut.isPending ? "Encrypting & Saving..." : "Save Provider Settings"}
                </button>
              </div>
            )}

            {canTrigger && (
              <div className="space-y-3 rounded-lg border border-border bg-card p-4 text-xs">
                <h2 className="text-sm font-semibold">Send Direct Test Message (Real or Sandbox)</h2>
                <p className="text-muted-foreground">
                  Test your Email / WhatsApp / SMS setup to your own address or phone number before Go-Live.
                </p>
                <div className="grid grid-cols-2 gap-2">
                  <select
                    value={testChannel}
                    onChange={(e) => setTestChannel(e.target.value as "email" | "whatsapp" | "sms")}
                    className="rounded border border-border bg-background px-2 py-1.5"
                  >
                    <option value="email">Email (SMTP)</option>
                    <option value="whatsapp">WhatsApp</option>
                    <option value="sms">SMS</option>
                  </select>
                  <label className="flex items-center gap-2 rounded border border-border bg-background px-2.5 py-1.5">
                    <input
                      type="checkbox"
                      checked={testLive}
                      onChange={(e) => setTestLive(e.target.checked)}
                    />
                    <span>Use Live Provider</span>
                  </label>
                </div>
                <input
                  type="text"
                  value={testRecipient}
                  onChange={(e) => setTestRecipient(e.target.value)}
                  placeholder={
                    testChannel === "email" ? "yourname@gmail.com" : "+97798XXXXXXXX"
                  }
                  className="w-full rounded border border-border bg-background px-2.5 py-1.5"
                />
                <textarea
                  rows={2}
                  value={testBody}
                  onChange={(e) => setTestBody(e.target.value)}
                  className="w-full rounded border border-border bg-background px-2.5 py-1.5"
                />
                <button
                  type="button"
                  onClick={() => testSendMut.mutate()}
                  disabled={testSendMut.isPending || !testRecipient.trim()}
                  className="rounded-md bg-primary px-3 py-1.5 font-medium text-primary-foreground hover:opacity-90 disabled:opacity-50"
                >
                  {testSendMut.isPending ? "Sending..." : "Send Test Message"}
                </button>
                {testResult && (
                  <div className="rounded border border-border bg-surface-subtle p-2.5 text-[11px]">
                    <div>
                      <strong>Provider:</strong> {testResult.provider_name} ·{" "}
                      <strong>Status:</strong> {testResult.delivery_status.toUpperCase()}
                    </div>
                    {testResult.provider_reference && (
                      <div>
                        <strong>Reference:</strong> {testResult.provider_reference}
                      </div>
                    )}
                    {testResult.error_message && (
                      <div className="text-rose-600 dark:text-rose-400">
                        <strong>Error ({testResult.error_code}):</strong> {testResult.error_message}
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
