"use client";

import React, { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Calendar, GitCompare, Play, RotateCcw, Trash2 } from "lucide-react";

import {
  ApiError,
  apiFetch,
  type AuthStatus,
  type DueSnapshotResponse,
  type HolidayRecord,
  type PartySummaryRecord,
  type PolicyDiffResponse,
  type PolicyRecord,
  type PolicySimulationDecision,
  type PolicySimulationResponse,
  type SystemSettingRecord,
} from "@/lib/api";
import {
  formatAgingBucket,
  formatDateTime,
  formatDecision,
  formatNpr,
  formatReason,
  formatShortDate,
  formatStage,
  formatStepName,
} from "@/lib/format";
import { NoticeBar, PageHeader } from "@/components/ui/WorkspacePrimitives";

export default function SettingsPage() {
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<"simulator" | "policy" | "holidays">("simulator");

  // Policy Editor state
  const [quietStart, setQuietStart] = useState("20:00");
  const [quietEnd, setQuietEnd] = useState("08:00");
  const [sendStart, setSendStart] = useState("08:00");
  const [sendEnd, setSendEnd] = useState("20:00");
  const [minOut, setMinOut] = useState("500.00");
  const [autoMax, setAutoMax] = useState("100000.00");
  const [cooldownDays, setCooldownDays] = useState(3);
  const [max30d, setMax30d] = useState(4);
  const [pauseStale, setPauseStale] = useState(true);
  const [weeklyOff, setWeeklyOff] = useState("SAT");
  const [bucketsText, setBucketsText] = useState("1-7,8-15,16-30,31-60,60+");

  // Diff state
  const [diffFrom, setDiffFrom] = useState<number>(1);
  const [diffTo, setDiffTo] = useState<number>(1);

  // Simulator state
  const [simDateTime, setSimDateTime] = useState("2026-11-22T10:30");
  const [simPartyId, setSimPartyId] = useState("");
  const [simResult, setSimResult] = useState<PolicySimulationResponse | null>(null);
  const [selectedSimItem, setSelectedSimItem] = useState<PolicySimulationDecision | null>(null);

  // Holiday state
  const [holidayDate, setHolidayDate] = useState("2026-10-20");
  const [holidayName, setHolidayName] = useState("Dashain Public Holiday");
  const [holidayRecurring, setHolidayRecurring] = useState(false);

  const [feedback, setFeedback] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [newAllowContact, setNewAllowContact] = useState("");

  const { data: auth } = useQuery<AuthStatus>({
    queryKey: ["auth", "me"],
    queryFn: () => apiFetch<AuthStatus>("/auth/me"),
  });
  const canManagePolicy = auth?.user.role === "owner_admin";

  const { data: policies = [] } = useQuery<PolicyRecord[], ApiError>({
    queryKey: ["policies"],
    queryFn: () => apiFetch<PolicyRecord[]>("/policies"),
  });

  const { data: holidays = [] } = useQuery<HolidayRecord[], ApiError>({
    queryKey: ["policies", "holidays"],
    queryFn: () => apiFetch<HolidayRecord[]>("/policies/holidays"),
  });

  const { data: parties = [] } = useQuery<PartySummaryRecord[], ApiError>({
    queryKey: ["parties", "sim-dropdown"],
    queryFn: () => apiFetch<PartySummaryRecord[]>("/parties?limit=100"),
  });

  const { data: dueSnapshot } = useQuery<DueSnapshotResponse, ApiError>({
    queryKey: ["policies", "due-snapshot"],
    queryFn: () => apiFetch<DueSnapshotResponse>("/policies/due-snapshot"),
  });

  const { data: diffData } = useQuery<PolicyDiffResponse, ApiError>({
    queryKey: ["policies", "diff", diffFrom, diffTo],
    queryFn: () =>
      apiFetch<PolicyDiffResponse>(`/policies/diff?from_version=${diffFrom}&to_version=${diffTo}`),
    enabled: policies.length >= 2 && diffFrom !== diffTo,
  });

  const { data: companySettings } = useQuery<SystemSettingRecord, ApiError>({
    queryKey: ["companies", "current", "settings"],
    queryFn: () => apiFetch<SystemSettingRecord>("/companies/current/settings"),
  });

  const updateAllowlistMutation = useMutation({
    mutationFn: (nextList: string[]) =>
      apiFetch<SystemSettingRecord>("/companies/current/settings", {
        method: "PATCH",
        body: JSON.stringify({ pilot_allowlist_json: nextList }),
      }),
    onSuccess: () => {
      setErrorMsg(null);
      setNewAllowContact("");
      setFeedback("Updated test-contact allowlist.");
      void queryClient.invalidateQueries({ queryKey: ["companies", "current", "settings"] });
      void queryClient.invalidateQueries({ queryKey: ["companies", "current", "admin-overview"] });
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const activePolicy = policies.find((p) => p.is_active) ?? policies[0];

  useEffect(() => {
    if (!activePolicy) return;
    const cfg = activePolicy.rule_config_json;
    if (typeof cfg.quiet_hours_start === "string") setQuietStart(cfg.quiet_hours_start);
    if (typeof cfg.quiet_hours_end === "string") setQuietEnd(cfg.quiet_hours_end);
    if (typeof cfg.send_window_start === "string") setSendStart(cfg.send_window_start);
    if (typeof cfg.send_window_end === "string") setSendEnd(cfg.send_window_end);
    if (cfg.min_outstanding_npr !== undefined) setMinOut(String(cfg.min_outstanding_npr));
    if (cfg.auto_send_max_amount_npr !== undefined) setAutoMax(String(cfg.auto_send_max_amount_npr));
    if (typeof cfg.cooldown_days === "number") setCooldownDays(cfg.cooldown_days);
    if (typeof cfg.max_reminders_per_30_days === "number") {
      setMax30d(cfg.max_reminders_per_30_days);
    }
    if (typeof cfg.pause_on_stale_data === "boolean") setPauseStale(cfg.pause_on_stale_data);
    if (Array.isArray(cfg.weekly_off_days)) {
      setWeeklyOff(cfg.weekly_off_days.join(","));
    }
    if (Array.isArray(cfg.ageing_buckets)) {
      setBucketsText(cfg.ageing_buckets.join(","));
    }
    if (policies.length >= 2) {
      setDiffTo(policies[0]?.version ?? 1);
      setDiffFrom(policies[1]?.version ?? 1);
    }
  }, [activePolicy, policies]);

  const createVersionMutation = useMutation({
    mutationFn: () => {
      const hhmm = /^([01]\d|2[0-3]):[0-5]\d$/;
      if (
        !hhmm.test(quietStart) ||
        !hhmm.test(quietEnd) ||
        !hhmm.test(sendStart) ||
        !hhmm.test(sendEnd)
      ) {
        throw new Error("Quiet hours and daytime window must use HH:MM (24-hour) format.");
      }
      const minVal = Number.parseFloat(minOut);
      const autoVal = Number.parseFloat(autoMax);
      if (Number.isNaN(minVal) || minVal < 0 || Number.isNaN(autoVal) || autoVal < minVal) {
        throw new Error("Approval cap must be a valid amount >= minimum outstanding NPR.");
      }
      if (cooldownDays < 0 || max30d < 1) {
        throw new Error("Cooldown days must be >= 0 and max reminders/30d must be >= 1.");
      }
      const offDays = weeklyOff
        .split(",")
        .map((s) => s.trim().toUpperCase())
        .filter(Boolean);
      const allDays = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"].filter(
        (d) => !offDays.includes(d),
      );
      const buckets = bucketsText
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      if (buckets.length === 0) {
        throw new Error("Specify at least one overdue ageing bucket (e.g. 1-7,8-15,16-30).");
      }
      return apiFetch<PolicyRecord>("/policies", {
        method: "POST",
        body: JSON.stringify({
          activate: true,
          rule_config: {
            ...(activePolicy?.rule_config_json ?? {}),
            quiet_hours_start: quietStart,
            quiet_hours_end: quietEnd,
            send_window_start: sendStart,
            send_window_end: sendEnd,
            weekly_off_days: offDays,
            allowed_days: allDays,
            min_outstanding_npr: minOut,
            auto_send_max_amount_npr: autoMax,
            cooldown_days: cooldownDays,
            max_reminders_per_30_days: max30d,
            pause_on_stale_data: pauseStale,
            ageing_buckets: buckets,
          },
        }),
      });
    },
    onSuccess: (res) => {
      setErrorMsg(null);
      setFeedback(`Saved and activated Policy v${res.version}.`);
      void queryClient.invalidateQueries({ queryKey: ["policies"] });
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const rollbackMutation = useMutation({
    mutationFn: (version: number) =>
      apiFetch<PolicyRecord>(`/policies/${version}/activate`, { method: "POST" }),
    onSuccess: (res) => {
      setErrorMsg(null);
      setFeedback(`Switched active policy to v${res.version}.`);
      void queryClient.invalidateQueries({ queryKey: ["policies"] });
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const simulateMutation = useMutation({
    mutationFn: () => {
      const isoLocal = `${simDateTime}:00+05:45`;
      return apiFetch<PolicySimulationResponse>("/policies/simulate", {
        method: "POST",
        body: JSON.stringify({
          as_of_datetime: isoLocal,
          party_id: simPartyId ? Number.parseInt(simPartyId, 10) : null,
          limit: 50,
        }),
      });
    },
    onSuccess: (res) => {
      setErrorMsg(null);
      setSimResult(res);
      setSelectedSimItem(res.decisions[0] ?? null);
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const evaluateNowMutation = useMutation({
    mutationFn: () =>
      apiFetch<{ evaluated_count: number; policy_version: number }>("/policies/evaluate-now", {
        method: "POST",
      }),
    onSuccess: (res) => {
      setErrorMsg(null);
      setFeedback(
        `Saved policy decisions for ${res.evaluated_count} open customer accounts (Policy v${res.policy_version}).`,
      );
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const addHolidayMutation = useMutation({
    mutationFn: () =>
      apiFetch<HolidayRecord>("/policies/holidays", {
        method: "POST",
        body: JSON.stringify({
          holiday_date: holidayDate,
          name: holidayName,
          is_recurring: holidayRecurring,
        }),
      }),
    onSuccess: () => {
      setErrorMsg(null);
      setFeedback("Holiday added to calendar.");
      void queryClient.invalidateQueries({ queryKey: ["policies", "holidays"] });
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const deleteHolidayMutation = useMutation({
    mutationFn: (id: number) => apiFetch(`/policies/holidays/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      setErrorMsg(null);
      setFeedback("Holiday removed.");
      void queryClient.invalidateQueries({ queryKey: ["policies", "holidays"] });
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Rules Engine & Dry-Run Lab"
        title="Reminder Policy & Settings"
        subtitle={`Control when customers are reminded, test scenarios safely without sending messages, and manage holidays.${
          activePolicy ? ` Active rules: Version ${activePolicy.version}.` : ""
        }`}
        actions={
          canManagePolicy && (
            <button
              type="button"
              onClick={() => evaluateNowMutation.mutate()}
              disabled={evaluateNowMutation.isPending}
              className="khata-btn-outline"
            >
              Save Today&apos;s Evaluation Snapshot
            </button>
          )
        }
      />

      {feedback && <NoticeBar tone="success">{feedback}</NoticeBar>}
      {errorMsg && <NoticeBar tone="danger">{errorMsg}</NoticeBar>}

      <div className="inline-flex flex-wrap rounded-md border border-border bg-surface-subtle p-1">
        <button
          type="button"
          onClick={() => setTab("simulator")}
          className={`rounded px-3.5 py-1.5 text-xs font-semibold transition-colors ${
            tab === "simulator"
              ? "bg-card text-foreground shadow-sm"
              : "text-muted-foreground hover:text-foreground"
          }`}
        >
          Test Policy (Simulator)
        </button>
        <button
          type="button"
          onClick={() => setTab("policy")}
          className={`rounded px-3.5 py-1.5 text-xs font-semibold transition-colors ${
            tab === "policy"
              ? "bg-card text-foreground shadow-sm"
              : "text-muted-foreground hover:text-foreground"
          }`}
        >
          Rules &amp; Version History ({policies.length})
        </button>
        <button
          type="button"
          onClick={() => setTab("holidays")}
          className={`rounded px-3.5 py-1.5 text-xs font-semibold transition-colors ${
            tab === "holidays"
              ? "bg-card text-foreground shadow-sm"
              : "text-muted-foreground hover:text-foreground"
          }`}
        >
          Holidays &amp; Overdue Summary
        </button>
      </div>

      {tab === "simulator" && (
        <div className="space-y-5">
          <section className="khata-sheet space-y-4 p-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold">
                  Preview Customer Decisions (Safe Dry Run)
                </h2>
                <p className="text-xs text-muted-foreground">
                  Pick any date and time to see which customers will receive reminders, need approval, or be paused. No messages are sent.
                </p>
              </div>
              <div className="flex flex-wrap gap-1.5 text-xs">
                <button
                  type="button"
                  onClick={() => setSimDateTime("2026-11-22T10:30")}
                  className="rounded-md border border-border px-2.5 py-1 hover:bg-muted"
                >
                  Working Day 10:30
                </button>
                <button
                  type="button"
                  onClick={() => setSimDateTime("2026-11-21T10:30")}
                  className="rounded-md border border-border px-2.5 py-1 hover:bg-muted"
                >
                  Saturday (Off Day)
                </button>
                <button
                  type="button"
                  onClick={() => setSimDateTime("2026-11-22T21:30")}
                  className="rounded-md border border-border px-2.5 py-1 hover:bg-muted"
                >
                  Night Quiet Hours (21:30)
                </button>
                <button
                  type="button"
                  onClick={() => setSimDateTime("2026-04-14T10:30")}
                  className="rounded-md border border-border px-2.5 py-1 hover:bg-muted"
                >
                  Public Holiday
                </button>
              </div>
            </div>

            <div className="grid gap-3 sm:grid-cols-3">
              <div>
                <label className="text-xs font-medium text-muted-foreground block mb-1">
                  Test Date & Time (Nepal Time)
                </label>
                <input
                  type="datetime-local"
                  value={simDateTime}
                  onChange={(e) => setSimDateTime(e.target.value)}
                  className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="text-xs font-medium text-muted-foreground block mb-1">
                  Customer (optional)
                </label>
                <select
                  value={simPartyId}
                  onChange={(e) => setSimPartyId(e.target.value)}
                  className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm"
                >
                  <option value="">First 50 Customers</option>
                  {parties.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.display_name} ({p.busy_party_code})
                    </option>
                  ))}
                </select>
              </div>
              <div className="flex items-end">
                <button
                  type="button"
                  onClick={() => simulateMutation.mutate()}
                  disabled={simulateMutation.isPending}
                  className="w-full inline-flex items-center justify-center gap-2 rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-primary-foreground hover:opacity-90"
                >
                  <Play className="h-4 w-4" />
                  Run Preview
                </button>
              </div>
            </div>
          </section>

          {simResult && (
            <>
              <div className="grid gap-3 sm:grid-cols-4">
                {(["eligible", "approval_required", "scheduled", "blocked"] as const).map((k) => (
                  <div key={k} className="rounded-xl border border-border bg-card p-4">
                    <div className="text-xs font-medium text-muted-foreground">
                      {formatDecision(k)}
                    </div>
                    <div className="mt-1 text-2xl font-bold">
                      {simResult.summary_counts[k] ?? 0}
                    </div>
                  </div>
                ))}
              </div>

              <div className="grid gap-5 lg:grid-cols-2">
                <section className="rounded-xl border border-border bg-card overflow-x-auto max-h-[520px] overflow-y-auto">
                  <table className="w-full text-left text-sm">
                    <thead className="border-b border-border bg-muted/40 text-xs uppercase text-muted-foreground">
                      <tr>
                        <th className="px-4 py-2.5">Customer</th>
                        <th className="px-4 py-2.5 text-right">Due Balance</th>
                        <th className="px-4 py-2.5">Stage</th>
                        <th className="px-4 py-2.5">Result</th>
                      </tr>
                    </thead>
                    <tbody>
                      {simResult.decisions.map((d) => (
                        <tr
                          key={d.party_id}
                          onClick={() => setSelectedSimItem(d)}
                          className={`cursor-pointer border-b border-border last:border-none hover:bg-muted/40 ${
                            selectedSimItem?.party_id === d.party_id ? "bg-muted/60" : ""
                          }`}
                        >
                          <td className="px-4 py-2.5">
                            <div className="font-medium text-sm">{d.party_name}</div>
                            <div className="text-xs text-muted-foreground">{d.party_code}</div>
                          </td>
                          <td className="px-4 py-2.5 text-right tabular-nums text-xs font-medium">
                            {formatNpr(d.outstanding_amount)}
                          </td>
                          <td className="px-4 py-2.5 text-xs">
                            <div className="font-medium">{formatStage(d.stage)}</div>
                            <div className="text-muted-foreground">
                              {formatAgingBucket(d.aging_bucket)}
                            </div>
                          </td>
                          <td className="px-4 py-2.5 text-xs">
                            <span
                              className={`inline-block rounded-full px-2.5 py-0.5 font-semibold ${
                                d.decision === "eligible"
                                  ? "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400"
                                  : d.decision === "approval_required"
                                    ? "bg-amber-500/15 text-amber-600 dark:text-amber-400"
                                    : d.decision === "scheduled"
                                      ? "bg-blue-500/15 text-blue-600 dark:text-blue-400"
                                      : "bg-destructive/15 text-destructive"
                              }`}
                            >
                              {formatDecision(d.decision)}
                            </span>
                            <div className="mt-1 text-muted-foreground">
                              {d.reasons.map(formatReason).join("; ")}
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </section>

                <section className="rounded-xl border border-border bg-card p-5 space-y-4">
                  {selectedSimItem ? (
                    <>
                      <div>
                        <h3 className="text-base font-semibold">
                          Why &ldquo;{formatDecision(selectedSimItem.decision)}&rdquo; —{" "}
                          {selectedSimItem.party_name}
                        </h3>
                        <p className="mt-1 text-xs text-muted-foreground">
                          Channel: {selectedSimItem.selected_channel ?? "None"} • Language:{" "}
                          {selectedSimItem.language.toUpperCase()} • Balance:{" "}
                          {formatNpr(selectedSimItem.outstanding_amount)}
                        </p>
                      </div>
                      <div className="space-y-2">
                        {selectedSimItem.step_trace.map((st) => (
                          <div
                            key={st.step_no}
                            className="rounded-lg border border-border bg-background px-3.5 py-2.5 text-xs"
                          >
                            <div className="flex items-center justify-between font-semibold">
                              <span>{formatStepName(st.check_name)}</span>
                              <span
                                className={
                                  st.passed
                                    ? "text-emerald-600 dark:text-emerald-400"
                                    : "text-amber-600 dark:text-amber-400"
                                }
                              >
                                {st.passed ? "Passed" : formatDecision(st.outcome)}
                              </span>
                            </div>
                            <div className="mt-1 text-muted-foreground">{st.detail}</div>
                          </div>
                        ))}
                      </div>
                    </>
                  ) : (
                    <div className="text-sm text-muted-foreground">
                      Click any customer on the left to see step-by-step why that decision was made.
                    </div>
                  )}
                </section>
              </div>
            </>
          )}
        </div>
      )}

      {tab === "policy" && (
        <div className="grid gap-6 lg:grid-cols-2">
          <section className="rounded-xl border border-border bg-card p-5 space-y-4">
            <h2 className="text-base font-semibold">
              Reminder Rules {canManagePolicy ? "(Saves New Version)" : "(Read Only)"}
            </h2>
            <div className="grid gap-3 sm:grid-cols-2 text-xs">
              <label className="space-y-1">
                <span className="font-medium text-muted-foreground">Quiet Hours Start</span>
                <input
                  value={quietStart}
                  onChange={(e) => setQuietStart(e.target.value)}
                  className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm"
                />
              </label>
              <label className="space-y-1">
                <span className="font-medium text-muted-foreground">Quiet Hours End</span>
                <input
                  value={quietEnd}
                  onChange={(e) => setQuietEnd(e.target.value)}
                  className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm"
                />
              </label>
              <label className="space-y-1">
                <span className="font-medium text-muted-foreground">Daytime Window Start</span>
                <input
                  value={sendStart}
                  onChange={(e) => setSendStart(e.target.value)}
                  className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm"
                />
              </label>
              <label className="space-y-1">
                <span className="font-medium text-muted-foreground">Daytime Window End</span>
                <input
                  value={sendEnd}
                  onChange={(e) => setSendEnd(e.target.value)}
                  className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm"
                />
              </label>
              <label className="space-y-1">
                <span className="font-medium text-muted-foreground">Minimum Due (NPR)</span>
                <input
                  value={minOut}
                  onChange={(e) => setMinOut(e.target.value)}
                  className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm"
                />
              </label>
              <label className="space-y-1">
                <span className="font-medium text-muted-foreground">
                  Owner Approval Above (NPR)
                </span>
                <input
                  value={autoMax}
                  onChange={(e) => setAutoMax(e.target.value)}
                  className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm"
                />
              </label>
              <label className="space-y-1">
                <span className="font-medium text-muted-foreground">Cooldown Days</span>
                <input
                  type="number"
                  value={cooldownDays}
                  onChange={(e) => setCooldownDays(Number(e.target.value))}
                  className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm"
                />
              </label>
              <label className="space-y-1">
                <span className="font-medium text-muted-foreground">Max Reminders / 30 Days</span>
                <input
                  type="number"
                  value={max30d}
                  onChange={(e) => setMax30d(Number(e.target.value))}
                  className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm"
                />
              </label>
              <label className="space-y-1">
                <span className="font-medium text-muted-foreground">Weekly Off Day(s)</span>
                <input
                  value={weeklyOff}
                  onChange={(e) => setWeeklyOff(e.target.value)}
                  className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm"
                />
              </label>
              <label className="space-y-1">
                <span className="font-medium text-muted-foreground">Overdue Ageing Buckets</span>
                <input
                  value={bucketsText}
                  onChange={(e) => setBucketsText(e.target.value)}
                  className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm"
                />
              </label>
            </div>
            <label className="inline-flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={pauseStale}
                onChange={(e) => setPauseStale(e.target.checked)}
              />
              Automatically pause reminders if BUSY sync is overdue
            </label>
            {canManagePolicy && (
              <div>
                <button
                  type="button"
                  onClick={() => createVersionMutation.mutate()}
                  disabled={createVersionMutation.isPending}
                  className="rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-primary-foreground hover:opacity-90"
                >
                  Save & Activate New Version
                </button>
              </div>
            )}
          </section>

          <section className="rounded-xl border border-border bg-card p-5 space-y-4">
            <h2 className="text-base font-semibold">Saved Policy Versions</h2>
            <div className="divide-y divide-border rounded-lg border border-border bg-background">
              {policies.map((p) => (
                <div
                  key={p.id}
                  className="flex items-center justify-between px-4 py-3 text-sm"
                >
                  <div>
                    <span className="font-semibold">Version {p.version}</span>
                    {p.is_active && (
                      <span className="ml-2 rounded-full bg-emerald-500/15 px-2 py-0.5 text-xs font-medium text-emerald-600 dark:text-emerald-400">
                        Active
                      </span>
                    )}
                    <div className="text-xs text-muted-foreground">
                      Created {formatDateTime(p.created_at)}
                    </div>
                  </div>
                  {canManagePolicy && !p.is_active && (
                    <button
                      type="button"
                      onClick={() => rollbackMutation.mutate(p.version)}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted"
                    >
                      <RotateCcw className="h-3.5 w-3.5" />
                      Switch to v{p.version}
                    </button>
                  )}
                </div>
              ))}
            </div>

            {policies.length >= 2 && (
              <div className="space-y-2 pt-3 border-t border-border text-xs">
                <div className="flex items-center gap-2 font-semibold text-sm">
                  <GitCompare className="h-4 w-4 text-primary" />
                  Compare Changes
                </div>
                <div className="flex items-center gap-2">
                  <select
                    value={diffFrom}
                    onChange={(e) => setDiffFrom(Number(e.target.value))}
                    className="rounded border border-border bg-background px-2.5 py-1.5"
                  >
                    {policies.map((p) => (
                      <option key={p.id} value={p.version}>
                        Version {p.version}
                      </option>
                    ))}
                  </select>
                  <span>→</span>
                  <select
                    value={diffTo}
                    onChange={(e) => setDiffTo(Number(e.target.value))}
                    className="rounded border border-border bg-background px-2.5 py-1.5"
                  >
                    {policies.map((p) => (
                      <option key={p.id} value={p.version}>
                        Version {p.version}
                      </option>
                    ))}
                  </select>
                </div>
                {diffData && (
                  <div className="space-y-1.5 rounded-lg border border-border bg-background p-3">
                    {diffData.changes.length === 0 ? (
                      <div className="text-muted-foreground">No changes between these versions.</div>
                    ) : (
                      diffData.changes.map((c) => (
                        <div key={c.field} className="text-xs">
                          <span className="font-semibold">{c.field.replaceAll("_", " ")}</span>:{" "}
                          <span className="text-destructive">{String(c.old_value)}</span> →{" "}
                          <span className="text-emerald-600 dark:text-emerald-400">
                            {String(c.new_value)}
                          </span>
                        </div>
                      ))
                    )}
                  </div>
                )}
              </div>
            )}

            <div className="space-y-2.5 pt-3 border-t border-border text-xs">
              <div>
                <h3 className="font-semibold text-sm">Test-Contact Allowlist (Pilot Safety)</h3>
                <p className="text-muted-foreground">
                  Restrict pilot/sandbox outbound testing to vetted internal phone numbers or emails.
                </p>
              </div>
              {canManagePolicy && (
                <div className="flex gap-2">
                  <input
                    type="text"
                    aria-label="Allowlist contact"
                    value={newAllowContact}
                    onChange={(e) => setNewAllowContact(e.target.value)}
                    placeholder="+9779800000000 or qa@company.com"
                    className="khata-input flex-1 text-xs"
                  />
                  <button
                    type="button"
                    disabled={!newAllowContact.trim() || updateAllowlistMutation.isPending}
                    onClick={() => {
                      const entry = newAllowContact.trim();
                      const current = companySettings?.pilot_allowlist_json ?? [];
                      if (!current.includes(entry)) {
                        updateAllowlistMutation.mutate([...current, entry]);
                      }
                    }}
                    className="khata-btn-primary text-xs"
                  >
                    Add Contact
                  </button>
                </div>
              )}
              <div className="flex flex-wrap gap-1.5">
                {(companySettings?.pilot_allowlist_json ?? []).length === 0 ? (
                  <span className="text-muted-foreground">
                    No pilot allowlist contacts configured yet.
                  </span>
                ) : (
                  (companySettings?.pilot_allowlist_json ?? []).map((item) => (
                    <span
                      key={item}
                      className="inline-flex items-center gap-1.5 rounded-full border border-border bg-surface-subtle px-2.5 py-1 font-mono text-[11px]"
                    >
                      <span>{item}</span>
                      {canManagePolicy && (
                        <button
                          type="button"
                          aria-label={`Remove ${item}`}
                          onClick={() =>
                            updateAllowlistMutation.mutate(
                              (companySettings?.pilot_allowlist_json ?? []).filter(
                                (x) => x !== item,
                              ),
                            )
                          }
                          className="text-destructive hover:opacity-75"
                        >
                          ×
                        </button>
                      )}
                    </span>
                  ))
                )}
              </div>
            </div>
          </section>
        </div>
      )}

      {tab === "holidays" && (
        <div className="grid gap-6 lg:grid-cols-2">
          <section className="rounded-xl border border-border bg-card p-5 space-y-4">
            <h2 className="text-base font-semibold flex items-center gap-2">
              <Calendar className="h-4 w-4 text-primary" />
              Company Holiday Calendar ({holidays.length})
            </h2>
            {canManagePolicy && (
              <div className="grid gap-2 sm:grid-cols-3 text-xs">
                <input
                  type="date"
                  value={holidayDate}
                  onChange={(e) => setHolidayDate(e.target.value)}
                  className="rounded-lg border border-border bg-background px-3 py-2 text-sm"
                />
                <input
                  value={holidayName}
                  onChange={(e) => setHolidayName(e.target.value)}
                  placeholder="Holiday name"
                  className="rounded-lg border border-border bg-background px-3 py-2 text-sm"
                />
                <button
                  type="button"
                  onClick={() => addHolidayMutation.mutate()}
                  className="rounded-lg bg-primary px-3 py-2 text-xs font-semibold text-primary-foreground"
                >
                  Add Holiday
                </button>
                <label className="sm:col-span-3 inline-flex items-center gap-2 text-xs">
                  <input
                    type="checkbox"
                    checked={holidayRecurring}
                    onChange={(e) => setHolidayRecurring(e.target.checked)}
                  />
                  Repeat every year
                </label>
              </div>
            )}
            <div className="divide-y divide-border rounded-lg border border-border bg-background">
              {holidays.map((h) => (
                <div key={h.id} className="flex items-center justify-between px-4 py-2.5 text-sm">
                  <div>
                    <span className="font-medium">{h.name}</span>
                    <span className="ml-2 text-xs text-muted-foreground">
                      {formatShortDate(h.holiday_date)}
                    </span>
                    {h.is_recurring && (
                      <span className="ml-2 rounded-full bg-muted px-2 py-0.5 text-[11px]">
                        Annual
                      </span>
                    )}
                  </div>
                  {canManagePolicy && (
                    <button
                      type="button"
                      onClick={() => deleteHolidayMutation.mutate(h.id)}
                      className="text-destructive hover:opacity-80"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  )}
                </div>
              ))}
            </div>
          </section>

          <section className="rounded-xl border border-border bg-card p-5 space-y-3">
            <h2 className="text-base font-semibold">Overdue Ageing Summary</h2>
            {dueSnapshot && (
              <>
                <div className="text-xs text-muted-foreground">
                  As of {formatShortDate(dueSnapshot.as_of_date)} ({dueSnapshot.timezone}) •{" "}
                  {dueSnapshot.total_open_invoices.toLocaleString("en-IN")} open bills
                </div>
                <div className="divide-y divide-border rounded-lg border border-border bg-background">
                  {Object.entries(dueSnapshot.bucket_totals).map(([bucket, total]) => (
                    <div
                      key={bucket}
                      className="flex items-center justify-between px-4 py-2.5 text-sm"
                    >
                      <div>
                        <span className="font-medium">{formatAgingBucket(bucket)}</span>
                        <span className="ml-2 text-xs text-muted-foreground">
                          ({dueSnapshot.bucket_counts[bucket] ?? 0} bills)
                        </span>
                      </div>
                      <span className="tabular-nums font-semibold">{formatNpr(total)}</span>
                    </div>
                  ))}
                </div>
              </>
            )}
          </section>
        </div>
      )}
    </div>
  );
}
