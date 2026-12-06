"use client";

import React, { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Calendar, GitCompare, Play, RotateCcw, Settings, Trash2 } from "lucide-react";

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
} from "@/lib/api";

export default function SettingsPage() {
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<"policy" | "simulator" | "holidays">("simulator");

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
      setFeedback(`Created and activated Policy v${res.version}.`);
      void queryClient.invalidateQueries({ queryKey: ["policies"] });
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const rollbackMutation = useMutation({
    mutationFn: (version: number) =>
      apiFetch<PolicyRecord>(`/policies/${version}/activate`, { method: "POST" }),
    onSuccess: (res) => {
      setErrorMsg(null);
      setFeedback(`Activated / rolled back to Policy v${res.version}.`);
      void queryClient.invalidateQueries({ queryKey: ["policies"] });
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const simulateMutation = useMutation({
    mutationFn: () => {
      // Interpret picker value as Asia/Kathmandu (+05:45)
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
    mutationFn: () => apiFetch<{ evaluated_count: number; policy_version: number }>("/policies/evaluate-now", { method: "POST" }),
    onSuccess: (res) => {
      setErrorMsg(null);
      setFeedback(
        `Evaluated ${res.evaluated_count} due/overdue accounts against Policy v${res.policy_version}.`,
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
      setFeedback("Holiday added.");
      void queryClient.invalidateQueries({ queryKey: ["policies", "holidays"] });
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const deleteHolidayMutation = useMutation({
    mutationFn: (id: number) => apiFetch(`/policies/holidays/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      setErrorMsg(null);
      setFeedback("Holiday deleted.");
      void queryClient.invalidateQueries({ queryKey: ["policies", "holidays"] });
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight flex items-center gap-2">
            <Settings className="h-6 w-6 text-primary" />
            Policy Engine, Simulator & Settings
          </h1>
          <p className="text-xs text-muted-foreground">
            Active Policy: {activePolicy ? `v${activePolicy.version}` : "Loading..."} •
            Deterministic PDF §5.3 evaluation in company timezone.
          </p>
        </div>
        {canManagePolicy && (
          <button
            type="button"
            onClick={() => evaluateNowMutation.mutate()}
            disabled={evaluateNowMutation.isPending}
            className="rounded-lg border border-border bg-card px-3 py-2 text-xs font-medium hover:bg-muted"
          >
            Run Daily Evaluation Snapshot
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

      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          onClick={() => setTab("simulator")}
          className={`rounded-lg px-3.5 py-2 text-xs font-medium ${
            tab === "simulator"
              ? "bg-primary text-primary-foreground"
              : "border border-border bg-card hover:bg-muted"
          }`}
        >
          Policy Simulator (Dry Run)
        </button>
        <button
          type="button"
          onClick={() => setTab("policy")}
          className={`rounded-lg px-3.5 py-2 text-xs font-medium ${
            tab === "policy"
              ? "bg-primary text-primary-foreground"
              : "border border-border bg-card hover:bg-muted"
          }`}
        >
          Policy Editor & Versions ({policies.length})
        </button>
        <button
          type="button"
          onClick={() => setTab("holidays")}
          className={`rounded-lg px-3.5 py-2 text-xs font-medium ${
            tab === "holidays"
              ? "bg-primary text-primary-foreground"
              : "border border-border bg-card hover:bg-muted"
          }`}
        >
          Holidays & Ageing Snapshot
        </button>
      </div>

      {tab === "simulator" && (
        <div className="space-y-5">
          <section className="rounded-xl border border-border bg-card p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-semibold">
                Simulate &ldquo;What happens on Date X for Party Y&rdquo; (Zero Notifications Created)
              </h2>
              <div className="flex flex-wrap gap-1.5 text-[11px]">
                <button
                  type="button"
                  onClick={() => setSimDateTime("2026-11-22T10:30")}
                  className="rounded border border-border px-2 py-1 hover:bg-muted"
                >
                  Working Day 10:30
                </button>
                <button
                  type="button"
                  onClick={() => setSimDateTime("2026-11-21T10:30")}
                  className="rounded border border-border px-2 py-1 hover:bg-muted"
                >
                  Saturday (Weekly Off)
                </button>
                <button
                  type="button"
                  onClick={() => setSimDateTime("2026-11-22T21:30")}
                  className="rounded border border-border px-2 py-1 hover:bg-muted"
                >
                  Quiet Hours 21:30
                </button>
                <button
                  type="button"
                  onClick={() => setSimDateTime("2026-04-14T10:30")}
                  className="rounded border border-border px-2 py-1 hover:bg-muted"
                >
                  Nepali New Year Holiday
                </button>
              </div>
            </div>

            <div className="grid gap-3 sm:grid-cols-3">
              <div>
                <label className="text-xs text-muted-foreground block mb-1">
                  Local Date & Time (Nepal +05:45)
                </label>
                <input
                  type="datetime-local"
                  value={simDateTime}
                  onChange={(e) => setSimDateTime(e.target.value)}
                  className="w-full rounded-lg border border-border bg-background px-3 py-2 text-xs"
                />
              </div>
              <div>
                <label className="text-xs text-muted-foreground block mb-1">
                  Party (optional — blank = first 50)
                </label>
                <select
                  value={simPartyId}
                  onChange={(e) => setSimPartyId(e.target.value)}
                  className="w-full rounded-lg border border-border bg-background px-3 py-2 text-xs"
                >
                  <option value="">All sample parties (50)</option>
                  {parties.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.busy_party_code} — {p.display_name}
                    </option>
                  ))}
                </select>
              </div>
              <div className="flex items-end">
                <button
                  type="button"
                  onClick={() => simulateMutation.mutate()}
                  disabled={simulateMutation.isPending}
                  className="w-full inline-flex items-center justify-center gap-2 rounded-lg bg-primary px-4 py-2 text-xs font-semibold text-primary-foreground hover:opacity-90"
                >
                  <Play className="h-3.5 w-3.5" />
                  Run Simulation
                </button>
              </div>
            </div>
          </section>

          {simResult && (
            <>
              <div className="grid gap-3 sm:grid-cols-4">
                {(["eligible", "approval_required", "scheduled", "blocked"] as const).map((k) => (
                  <div key={k} className="rounded-xl border border-border bg-card p-4">
                    <div className="text-xs uppercase text-muted-foreground">{k}</div>
                    <div className="mt-1 text-xl font-bold">
                      {simResult.summary_counts[k] ?? 0}
                    </div>
                  </div>
                ))}
              </div>

              <div className="grid gap-5 lg:grid-cols-2">
                <section className="rounded-xl border border-border bg-card overflow-x-auto max-h-[500px] overflow-y-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-border bg-muted/40 uppercase text-muted-foreground">
                      <tr>
                        <th className="px-3 py-2">Party</th>
                        <th className="px-3 py-2">Amount</th>
                        <th className="px-3 py-2">Stage / Bucket</th>
                        <th className="px-3 py-2">Decision & Reasons</th>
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
                          <td className="px-3 py-2">
                            <div className="font-medium">{d.party_name}</div>
                            <div className="text-muted-foreground">{d.party_code}</div>
                          </td>
                          <td className="px-3 py-2 font-mono">{d.outstanding_amount}</td>
                          <td className="px-3 py-2">
                            <div>{d.stage ?? "—"}</div>
                            <div className="text-muted-foreground">{d.aging_bucket}</div>
                          </td>
                          <td className="px-3 py-2">
                            <span
                              className={`rounded-full px-2 py-0.5 font-semibold ${
                                d.decision === "eligible"
                                  ? "bg-emerald-500/15 text-emerald-500"
                                  : d.decision === "approval_required"
                                    ? "bg-amber-500/15 text-amber-500"
                                    : d.decision === "scheduled"
                                      ? "bg-blue-500/15 text-blue-500"
                                      : "bg-destructive/15 text-destructive"
                              }`}
                            >
                              {d.decision}
                            </span>
                            <div className="mt-1 text-[11px] text-muted-foreground">
                              {d.reasons.join(", ")}
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </section>

                <section className="rounded-xl border border-border bg-card p-4 space-y-3">
                  {selectedSimItem ? (
                    <>
                      <div className="text-sm font-semibold">
                        PDF §5.3 Trace — {selectedSimItem.party_code} ({selectedSimItem.decision})
                      </div>
                      <div className="text-xs text-muted-foreground">
                        Channel: {selectedSimItem.selected_channel ?? "none"} • Lang:{" "}
                        {selectedSimItem.language} • Idempotency:{" "}
                        <span className="font-mono">
                          {selectedSimItem.idempotency_key.slice(0, 14)}...
                        </span>
                      </div>
                      <div className="space-y-2">
                        {selectedSimItem.step_trace.map((st) => (
                          <div
                            key={st.step_no}
                            className="rounded border border-border bg-background px-3 py-2 text-xs"
                          >
                            <div className="flex items-center justify-between font-medium">
                              <span>
                                {st.step_no}. {st.check_name}
                              </span>
                              <span
                                className={
                                  st.passed ? "text-emerald-500" : "text-amber-500"
                                }
                              >
                                {st.outcome}
                              </span>
                            </div>
                            <div className="mt-0.5 text-muted-foreground">{st.detail}</div>
                          </div>
                        ))}
                      </div>
                    </>
                  ) : (
                    <div className="text-xs text-muted-foreground">
                      Select a simulation row to inspect the PDF §5.3 check trace.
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
            <h2 className="text-sm font-semibold">
              Configure Policy Rules {canManagePolicy ? "(Saves New Audited Version)" : "(Read-only)"}
            </h2>
            <div className="grid gap-3 sm:grid-cols-2 text-xs">
              <label className="space-y-1">
                <span className="text-muted-foreground">Quiet Hours Start</span>
                <input
                  value={quietStart}
                  onChange={(e) => setQuietStart(e.target.value)}
                  className="w-full rounded border border-border bg-background px-2.5 py-1.5"
                />
              </label>
              <label className="space-y-1">
                <span className="text-muted-foreground">Quiet Hours End</span>
                <input
                  value={quietEnd}
                  onChange={(e) => setQuietEnd(e.target.value)}
                  className="w-full rounded border border-border bg-background px-2.5 py-1.5"
                />
              </label>
              <label className="space-y-1">
                <span className="text-muted-foreground">Send Window Start</span>
                <input
                  value={sendStart}
                  onChange={(e) => setSendStart(e.target.value)}
                  className="w-full rounded border border-border bg-background px-2.5 py-1.5"
                />
              </label>
              <label className="space-y-1">
                <span className="text-muted-foreground">Send Window End</span>
                <input
                  value={sendEnd}
                  onChange={(e) => setSendEnd(e.target.value)}
                  className="w-full rounded border border-border bg-background px-2.5 py-1.5"
                />
              </label>
              <label className="space-y-1">
                <span className="text-muted-foreground">Min Outstanding (NPR)</span>
                <input
                  value={minOut}
                  onChange={(e) => setMinOut(e.target.value)}
                  className="w-full rounded border border-border bg-background px-2.5 py-1.5"
                />
              </label>
              <label className="space-y-1">
                <span className="text-muted-foreground">Approval Threshold (NPR)</span>
                <input
                  value={autoMax}
                  onChange={(e) => setAutoMax(e.target.value)}
                  className="w-full rounded border border-border bg-background px-2.5 py-1.5"
                />
              </label>
              <label className="space-y-1">
                <span className="text-muted-foreground">Cooldown Days</span>
                <input
                  type="number"
                  value={cooldownDays}
                  onChange={(e) => setCooldownDays(Number(e.target.value))}
                  className="w-full rounded border border-border bg-background px-2.5 py-1.5"
                />
              </label>
              <label className="space-y-1">
                <span className="text-muted-foreground">Max Reminders / 30 Days</span>
                <input
                  type="number"
                  value={max30d}
                  onChange={(e) => setMax30d(Number(e.target.value))}
                  className="w-full rounded border border-border bg-background px-2.5 py-1.5"
                />
              </label>
              <label className="space-y-1">
                <span className="text-muted-foreground">Weekly Off Days</span>
                <input
                  value={weeklyOff}
                  onChange={(e) => setWeeklyOff(e.target.value)}
                  className="w-full rounded border border-border bg-background px-2.5 py-1.5"
                />
              </label>
              <label className="space-y-1">
                <span className="text-muted-foreground">Ageing Buckets</span>
                <input
                  value={bucketsText}
                  onChange={(e) => setBucketsText(e.target.value)}
                  className="w-full rounded border border-border bg-background px-2.5 py-1.5"
                />
              </label>
            </div>
            <label className="inline-flex items-center gap-2 text-xs">
              <input
                type="checkbox"
                checked={pauseStale}
                onChange={(e) => setPauseStale(e.target.checked)}
              />
              Pause financial reminders automatically when BUSY sync data is stale
            </label>
            {canManagePolicy && (
              <div>
                <button
                  type="button"
                  onClick={() => createVersionMutation.mutate()}
                  disabled={createVersionMutation.isPending}
                  className="rounded-lg bg-primary px-4 py-2 text-xs font-semibold text-primary-foreground hover:opacity-90"
                >
                  Save & Activate New Policy Version
                </button>
              </div>
            )}
          </section>

          <section className="rounded-xl border border-border bg-card p-5 space-y-4">
            <h2 className="text-sm font-semibold">Version History, Rollback & Diff</h2>
            <div className="divide-y divide-border rounded border border-border bg-background">
              {policies.map((p) => (
                <div
                  key={p.id}
                  className="flex items-center justify-between px-3 py-2.5 text-xs"
                >
                  <div>
                    <span className="font-semibold">Version v{p.version}</span>
                    {p.is_active && (
                      <span className="ml-2 rounded bg-emerald-500/15 px-1.5 py-0.5 text-emerald-500">
                        ACTIVE
                      </span>
                    )}
                    <div className="text-[11px] text-muted-foreground">
                      Created {new Date(p.created_at).toLocaleString()}
                    </div>
                  </div>
                  {canManagePolicy && !p.is_active && (
                    <button
                      type="button"
                      onClick={() => rollbackMutation.mutate(p.version)}
                      className="inline-flex items-center gap-1 rounded border border-border px-2.5 py-1 hover:bg-muted"
                    >
                      <RotateCcw className="h-3 w-3" />
                      Activate / Rollback
                    </button>
                  )}
                </div>
              ))}
            </div>

            {policies.length >= 2 && (
              <div className="space-y-2 pt-2 border-t border-border text-xs">
                <div className="flex items-center gap-2 font-semibold">
                  <GitCompare className="h-4 w-4 text-primary" />
                  Compare Versions
                </div>
                <div className="flex items-center gap-2">
                  <select
                    value={diffFrom}
                    onChange={(e) => setDiffFrom(Number(e.target.value))}
                    className="rounded border border-border bg-background px-2 py-1"
                  >
                    {policies.map((p) => (
                      <option key={p.id} value={p.version}>
                        v{p.version}
                      </option>
                    ))}
                  </select>
                  <span>→</span>
                  <select
                    value={diffTo}
                    onChange={(e) => setDiffTo(Number(e.target.value))}
                    className="rounded border border-border bg-background px-2 py-1"
                  >
                    {policies.map((p) => (
                      <option key={p.id} value={p.version}>
                        v{p.version}
                      </option>
                    ))}
                  </select>
                </div>
                {diffData && (
                  <div className="space-y-1 rounded border border-border bg-background p-2.5">
                    {diffData.changes.length === 0 ? (
                      <div className="text-muted-foreground">No field differences.</div>
                    ) : (
                      diffData.changes.map((c) => (
                        <div key={c.field} className="font-mono text-[11px]">
                          <span className="font-semibold">{c.field}</span>:{" "}
                          <span className="text-destructive">{JSON.stringify(c.old_value)}</span> →{" "}
                          <span className="text-emerald-500">{JSON.stringify(c.new_value)}</span>
                        </div>
                      ))
                    )}
                  </div>
                )}
              </div>
            )}
          </section>
        </div>
      )}

      {tab === "holidays" && (
        <div className="grid gap-6 lg:grid-cols-2">
          <section className="rounded-xl border border-border bg-card p-5 space-y-4">
            <h2 className="text-sm font-semibold flex items-center gap-2">
              <Calendar className="h-4 w-4 text-primary" />
              Company Holiday Calendar ({holidays.length})
            </h2>
            {canManagePolicy && (
              <div className="grid gap-2 sm:grid-cols-3 text-xs">
                <input
                  type="date"
                  value={holidayDate}
                  onChange={(e) => setHolidayDate(e.target.value)}
                  className="rounded border border-border bg-background px-2.5 py-1.5"
                />
                <input
                  value={holidayName}
                  onChange={(e) => setHolidayName(e.target.value)}
                  placeholder="Holiday name"
                  className="rounded border border-border bg-background px-2.5 py-1.5"
                />
                <button
                  type="button"
                  onClick={() => addHolidayMutation.mutate()}
                  className="rounded bg-primary px-3 py-1.5 font-medium text-primary-foreground"
                >
                  Add Holiday
                </button>
                <label className="sm:col-span-3 inline-flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={holidayRecurring}
                    onChange={(e) => setHolidayRecurring(e.target.checked)}
                  />
                  Recurring annually
                </label>
              </div>
            )}
            <div className="divide-y divide-border rounded border border-border bg-background">
              {holidays.map((h) => (
                <div key={h.id} className="flex items-center justify-between px-3 py-2 text-xs">
                  <div>
                    <span className="font-mono">{h.holiday_date}</span> —{" "}
                    <span className="font-medium">{h.name}</span>
                    {h.is_recurring && (
                      <span className="ml-2 rounded bg-muted px-1.5 py-0.5 text-[10px]">
                        recurring
                      </span>
                    )}
                  </div>
                  {canManagePolicy && (
                    <button
                      type="button"
                      onClick={() => deleteHolidayMutation.mutate(h.id)}
                      className="text-destructive hover:opacity-80"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>
              ))}
            </div>
          </section>

          <section className="rounded-xl border border-border bg-card p-5 space-y-3">
            <h2 className="text-sm font-semibold">Live Due & Ageing Bucket Snapshot</h2>
            {dueSnapshot && (
              <>
                <div className="text-xs text-muted-foreground">
                  As-of: {dueSnapshot.as_of_date} ({dueSnapshot.timezone}) • Open Bills:{" "}
                  {dueSnapshot.total_open_invoices} • Computed:{" "}
                  {new Date(dueSnapshot.calculation_timestamp).toLocaleString()}
                </div>
                <div className="divide-y divide-border rounded border border-border bg-background">
                  {Object.entries(dueSnapshot.bucket_totals).map(([bucket, total]) => (
                    <div
                      key={bucket}
                      className="flex items-center justify-between px-3 py-2 text-xs"
                    >
                      <div>
                        <span className="font-semibold">{bucket}</span>{" "}
                        <span className="text-muted-foreground">
                          ({dueSnapshot.bucket_counts[bucket] ?? 0} bills)
                        </span>
                      </div>
                      <span className="font-mono font-semibold">NPR {total}</span>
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
