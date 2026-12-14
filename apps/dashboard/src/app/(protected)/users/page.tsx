"use client";

import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { CheckCircle2, Database, KeyRound, ShieldCheck, Users, XCircle } from "lucide-react";
import { useTranslations } from "next-intl";

import {
  ApiError,
  apiFetch,
  type AdminOverviewRecord,
  type DataMode,
  type SendMode,
  type SystemSettingRecord,
  type UserRecord,
  type UserRole,
} from "@/lib/api";
import { formatDateTime, formatStatus } from "@/lib/format";
import { ROLE_LABELS } from "@/lib/rbac";
import {
  ErrorState,
  NoticeBar,
  PageHeader,
  StatusPill,
  TableSkeleton,
} from "@/components/ui/WorkspacePrimitives";

const createUserSchema = z.object({
  email: z.string().email(),
  full_name: z.string().min(2),
  role: z.enum([
    "owner_admin",
    "accounts_manager",
    "accounts_staff",
    "supervisor_approver",
    "readonly_viewer",
  ]),
  password: z.string().min(12),
});

type CreateUserValues = z.infer<typeof createUserSchema>;
type AdminTab = "users" | "golive" | "ops";

export default function UsersPage() {
  const t = useTranslations("users");
  const tCommon = useTranslations("common");
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<AdminTab>("users");
  const [feedback, setFeedback] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [goLiveNotes, setGoLiveNotes] = useState("Owner verified pilot checklist readiness.");
  const [reconciliationTestDate, setReconciliationTestDate] = useState("");
  const [supportContact, setSupportContact] = useState("");
  const [attestations, setAttestations] = useState<Record<string, boolean>>({});

  const { data: users = [], isLoading, error } = useQuery<UserRecord[], ApiError>({
    queryKey: ["users"],
    queryFn: () => apiFetch<UserRecord[]>("/users"),
  });

  const adminQuery = useQuery<AdminOverviewRecord, ApiError>({
    queryKey: ["companies", "current", "admin-overview"],
    queryFn: () => apiFetch<AdminOverviewRecord>("/companies/current/admin-overview"),
  });

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors },
  } = useForm<CreateUserValues>({
    resolver: zodResolver(createUserSchema),
    defaultValues: { role: "accounts_staff" },
  });

  const createMutation = useMutation({
    mutationFn: (payload: CreateUserValues) =>
      apiFetch<UserRecord>("/users", { method: "POST", body: JSON.stringify(payload) }),
    onSuccess: () => {
      setErrorMsg(null);
      setFeedback("Operator user created.");
      reset();
      void queryClient.invalidateQueries({ queryKey: ["users"] });
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const updateUserMutation = useMutation({
    mutationFn: ({
      id,
      is_active,
      role,
    }: {
      id: number;
      is_active?: boolean;
      role?: UserRole;
    }) =>
      apiFetch<UserRecord>(`/users/${id}`, {
        method: "PATCH",
        body: JSON.stringify({ is_active, role }),
      }),
    onSuccess: () => {
      setErrorMsg(null);
      setFeedback("Updated operator account.");
      void queryClient.invalidateQueries({ queryKey: ["users"] });
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const updateModesMutation = useMutation({
    mutationFn: (payload: { data_mode?: DataMode; send_mode?: SendMode }) =>
      apiFetch<SystemSettingRecord>("/companies/current/settings", {
        method: "PATCH",
        body: JSON.stringify(payload),
      }),
    onSuccess: (res) => {
      setErrorMsg(null);
      setFeedback(`Updated runtime modes: DATA_MODE=${res.data_mode}, SEND_MODE=${res.send_mode}.`);
      void queryClient.invalidateQueries({ queryKey: ["companies"] });
      void queryClient.invalidateQueries({ queryKey: ["auth", "me"] });
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const goLiveMutation = useMutation({
    mutationFn: (approve: boolean) =>
      apiFetch<SystemSettingRecord>("/companies/current/go-live", {
        method: "POST",
        body: JSON.stringify({
          approve,
          notes: goLiveNotes,
          reconciliation_test_date: reconciliationTestDate || undefined,
          support_contact: supportContact || undefined,
          attestations,
        }),
      }),
    onSuccess: (res) => {
      setErrorMsg(null);
      setFeedback(
        res.go_live_approved
          ? "Go-Live checklist approved! Live sending can now be enabled when ready."
          : "Go-Live approval revoked; send mode locked safely.",
      );
      void queryClient.invalidateQueries({ queryKey: ["companies"] });
      void queryClient.invalidateQueries({ queryKey: ["auth", "me"] });
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const overview = adminQuery.data;

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Owner Control & Go-Live Governance"
        title="Admin Console & Users"
        subtitle="Manage RBAC operator roles, runtime safety modes, Go-Live checklist sign-off, masked credentials, and MySQL backups."
        actions={
          overview && (
            <StatusPill
              label={`${overview.settings.data_mode.toUpperCase()} · ${overview.settings.send_mode.toUpperCase()}`}
              tone={overview.settings.go_live_approved ? "success" : "warning"}
            />
          )
        }
      />

      {errorMsg && (
        <NoticeBar tone="danger" onDismiss={() => setErrorMsg(null)}>
          {errorMsg}
        </NoticeBar>
      )}
      {feedback && (
        <NoticeBar tone="success" onDismiss={() => setFeedback(null)}>
          {feedback}
        </NoticeBar>
      )}

      <div className="inline-flex flex-wrap rounded-md border border-border bg-surface-subtle p-1">
        {(
          [
            ["users", `Users & Roles (${users.length})`],
            ["golive", "Modes & Go-Live Checklist"],
            ["ops", "Masked Credentials & Backups"],
          ] as [AdminTab, string][]
        ).map(([k, lbl]) => (
          <button
            key={k}
            type="button"
            onClick={() => setTab(k)}
            className={`rounded px-3.5 py-1.5 text-xs font-semibold transition-colors ${
              tab === k
                ? "bg-card text-foreground shadow-sm"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            {lbl}
          </button>
        ))}
      </div>

      {tab === "users" && (
        <>
          {error && <ErrorState message={error.message} />}
          <form
            onSubmit={handleSubmit((vals) => createMutation.mutate(vals))}
            className="khata-sheet grid gap-3 p-4 sm:grid-cols-5"
          >
            <div>
              <input
                {...register("full_name")}
                placeholder={t("fullName")}
                className="khata-input w-full"
              />
              {errors.full_name && (
                <p className="mt-1 text-xs text-destructive">{errors.full_name.message}</p>
              )}
            </div>
            <div>
              <input
                {...register("email")}
                type="email"
                placeholder={t("email")}
                className="khata-input w-full"
              />
              {errors.email && (
                <p className="mt-1 text-xs text-destructive">{errors.email.message}</p>
              )}
            </div>
            <div>
              <select
                aria-label="User role"
                {...register("role")}
                className="khata-input w-full text-xs"
              >
                {(Object.keys(ROLE_LABELS) as UserRole[]).map((roleKey) => (
                  <option key={roleKey} value={roleKey}>
                    {ROLE_LABELS[roleKey]}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <input
                {...register("password")}
                type="password"
                placeholder={t("password")}
                className="khata-input w-full"
              />
              {errors.password && (
                <p className="mt-1 text-xs text-destructive">{errors.password.message}</p>
              )}
            </div>
            <button
              type="submit"
              disabled={createMutation.isPending}
              className="khata-btn-primary h-fit self-start py-2"
            >
              <Users className="h-3.5 w-3.5" />
              {t("submit")}
            </button>
          </form>

          <div className="khata-sheet overflow-x-auto">
            <table className="khata-table">
              <thead>
                <tr>
                  <th>{t("fullName")}</th>
                  <th>{t("email")}</th>
                  <th>{t("role")}</th>
                  <th>{tCommon("status")}</th>
                  <th className="text-right">Action</th>
                </tr>
              </thead>
              <tbody>
                {isLoading ? (
                  <TableSkeleton rows={5} cols={5} />
                ) : (
                  users.map((u) => (
                    <tr key={u.id}>
                      <td className="font-semibold">{u.full_name}</td>
                      <td className="font-mono text-xs text-muted-foreground">{u.email}</td>
                      <td>
                        <select
                          aria-label={`Role for ${u.email}`}
                          value={u.role}
                          onChange={(e) =>
                            updateUserMutation.mutate({
                              id: u.id,
                              role: e.target.value as UserRole,
                            })
                          }
                          className="khata-input py-1 text-xs"
                        >
                          {(Object.keys(ROLE_LABELS) as UserRole[]).map((rk) => (
                            <option key={rk} value={rk}>
                              {ROLE_LABELS[rk]}
                            </option>
                          ))}
                        </select>
                      </td>
                      <td>
                        <StatusPill
                          label={u.is_active ? tCommon("active") : tCommon("inactive")}
                          tone={u.is_active ? "success" : "neutral"}
                        />
                      </td>
                      <td className="text-right">
                        <button
                          type="button"
                          onClick={() =>
                            updateUserMutation.mutate({ id: u.id, is_active: !u.is_active })
                          }
                          className="khata-btn-outline py-1"
                        >
                          {u.is_active ? "Deactivate" : "Activate"}
                        </button>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </>
      )}

      {tab === "golive" && overview && (
        <div className="grid gap-6 lg:grid-cols-12">
          <section className="khata-sheet p-5 space-y-4 lg:col-span-5">
            <div className="border-b border-border pb-3">
              <h2 className="text-sm font-bold tracking-tight">Environment Mode Switches</h2>
              <p className="text-xs text-muted-foreground">
                Live sending stays locked until the Owner explicitly approves all required Go-Live checklist items.
              </p>
            </div>

            <div className="space-y-3 text-xs">
              <div>
                <div className="mb-1.5 font-semibold uppercase tracking-wide text-muted-foreground">
                  Data Mode
                </div>
                <div className="grid grid-cols-3 gap-2">
                  {(["demo", "shadow", "live"] as DataMode[]).map((dm) => (
                    <button
                      key={dm}
                      type="button"
                      onClick={() => updateModesMutation.mutate({ data_mode: dm })}
                      className={`rounded-md border px-3 py-2 font-semibold uppercase transition-colors ${
                        overview.settings.data_mode === dm
                          ? "border-primary bg-primary text-primary-foreground"
                          : "border-border bg-surface-subtle/40 hover:bg-surface-subtle"
                      }`}
                    >
                      {dm}
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <div className="mb-1.5 font-semibold uppercase tracking-wide text-muted-foreground">
                  Send Mode
                </div>
                <div className="grid grid-cols-3 gap-2">
                  {(["dry_run", "sandbox", "live"] as SendMode[]).map((sm) => (
                    <button
                      key={sm}
                      type="button"
                      onClick={() => updateModesMutation.mutate({ send_mode: sm })}
                      className={`rounded-md border px-3 py-2 font-semibold uppercase transition-colors ${
                        overview.settings.send_mode === sm
                          ? "border-primary bg-primary text-primary-foreground"
                          : "border-border bg-surface-subtle/40 hover:bg-surface-subtle"
                      }`}
                    >
                      {sm.replace("_", " ")}
                    </button>
                  ))}
                </div>
              </div>
            </div>
          </section>

          <section className="khata-sheet p-5 space-y-4 lg:col-span-7">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3">
              <div className="flex items-center gap-2">
                <ShieldCheck className="h-4 w-4 text-primary" />
                <div>
                  <h2 className="text-sm font-bold tracking-tight">
                    Owner Go-Live Checklist (PDF §16.1)
                  </h2>
                  <p className="text-xs text-muted-foreground">
                    All 8 PDF §16.1 readiness gates and Owner sign-off before live messaging unlocks · Release v0.1.0.
                  </p>
                </div>
              </div>
              <StatusPill
                label={overview.settings.go_live_approved ? "Go-Live Approved" : "Locked (Pilot Safe)"}
                tone={overview.settings.go_live_approved ? "success" : "warning"}
              />
            </div>

            <div className="divide-y divide-border rounded-md border border-border bg-background/60">
              {overview.checklist.map((item) => {
                const attKey = item.manual_attestation_key ?? null;
                const checked = item.passed || (attKey ? Boolean(attestations[attKey]) : false);
                return (
                  <div
                    key={item.key}
                    className="flex items-center justify-between gap-3 px-4 py-2.5 text-xs"
                  >
                    <div className="flex items-center gap-2.5">
                      {checked ? (
                        <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
                      ) : (
                        <XCircle className="h-4 w-4 shrink-0 text-amber-600" />
                      )}
                      <div>
                        <div className="flex items-center gap-1.5 font-semibold text-foreground">
                          {item.section && (
                            <span className="rounded bg-surface-subtle px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground">
                              {item.section}
                            </span>
                          )}
                          <span>{item.label}</span>
                        </div>
                        <div className="text-[11px] text-muted-foreground">{item.detail}</div>
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      {attKey && !overview.settings.go_live_approved && (
                        <label className="flex cursor-pointer items-center gap-1 rounded border border-border px-2 py-0.5 text-[11px] text-muted-foreground hover:text-foreground">
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={(e) =>
                              setAttestations((prev) => ({
                                ...prev,
                                [attKey]: e.target.checked,
                              }))
                            }
                            className="h-3 w-3 accent-primary"
                          />
                          Verify
                        </label>
                      )}
                      <StatusPill
                        label={checked ? "Ready" : item.required ? "Required" : "Sign-off"}
                        tone={checked ? "success" : item.required ? "warning" : "neutral"}
                      />
                    </div>
                  </div>
                );
              })}
            </div>

            <div className="grid gap-2 sm:grid-cols-2">
              <input
                type="date"
                aria-label="BUSY reconciliation test date"
                value={reconciliationTestDate}
                onChange={(e) => setReconciliationTestDate(e.target.value)}
                placeholder="Reconciliation test date"
                className="khata-input text-xs"
              />
              <input
                type="text"
                aria-label="Support and rollback contact"
                value={supportContact}
                onChange={(e) => setSupportContact(e.target.value)}
                placeholder="Support & rollback contact (name / phone / email)"
                className="khata-input text-xs"
              />
            </div>

            <div className="flex flex-wrap items-center gap-2 pt-1">
              <input
                type="text"
                aria-label="Go-live sign-off notes"
                value={goLiveNotes}
                onChange={(e) => setGoLiveNotes(e.target.value)}
                className="khata-input min-w-[220px] flex-1 text-xs"
              />
              {!overview.settings.go_live_approved ? (
                <button
                  type="button"
                  disabled={goLiveMutation.isPending}
                  onClick={() => goLiveMutation.mutate(true)}
                  className="khata-btn-primary text-xs"
                >
                  Approve Go-Live Checklist
                </button>
              ) : (
                <button
                  type="button"
                  disabled={goLiveMutation.isPending}
                  onClick={() => goLiveMutation.mutate(false)}
                  className="khata-btn-outline border-destructive/40 text-destructive text-xs hover:bg-destructive/10"
                >
                  Revoke Go-Live Approval
                </button>
              )}
            </div>
          </section>
        </div>
      )}

      {tab === "ops" && overview && (
        <div className="grid gap-6 lg:grid-cols-2">
          <section className="khata-sheet p-5 space-y-3">
            <div className="flex items-center gap-2 border-b border-border pb-3">
              <KeyRound className="h-4 w-4 text-primary" />
              <div>
                <h2 className="text-sm font-bold tracking-tight">
                  Masked Provider &amp; Agent Credentials
                </h2>
                <p className="text-xs text-muted-foreground">
                  All tokens remain Fernet-encrypted on server; raw secrets are never exposed to UI.
                </p>
              </div>
            </div>
            <div className="divide-y divide-border rounded-md border border-border bg-background/60 text-xs">
              <div className="flex items-center justify-between px-4 py-2.5">
                <span className="font-medium">BUSY Sync Agent Key ID</span>
                <span className="font-mono text-muted-foreground">
                  {overview.sync_agent_key_id || "not_provisioned"} ({overview.sync_agent_secret_masked})
                </span>
              </div>
              <div className="flex items-center justify-between px-4 py-2.5">
                <span className="font-medium">AI Drafting Provider Key</span>
                <StatusPill
                  label={overview.ai_provider_configured ? "Configured (Masked)" : "Not Configured"}
                  tone={overview.ai_provider_configured ? "success" : "neutral"}
                />
              </div>
              {overview.masked_providers.map((p) => (
                <div
                  key={`${p.channel}-${p.provider_name}`}
                  className="flex items-center justify-between px-4 py-2.5"
                >
                  <div>
                    <div className="font-semibold">
                      {p.channel.toUpperCase()} · {p.provider_name}
                    </div>
                    <div className="font-mono text-[11px] text-muted-foreground">
                      {JSON.stringify(p.public_config)}
                    </div>
                  </div>
                  <StatusPill
                    label={p.has_secret ? "Secret Encrypted" : "No Secret"}
                    tone={p.has_secret ? "success" : "warning"}
                  />
                </div>
              ))}
            </div>
          </section>

          <section className="khata-sheet p-5 space-y-3">
            <div className="flex items-center justify-between border-b border-border pb-3">
              <div className="flex items-center gap-2">
                <Database className="h-4 w-4 text-primary" />
                <div>
                  <h2 className="text-sm font-bold tracking-tight">Backup Status &amp; Jobs</h2>
                  <p className="font-mono text-[11px] text-muted-foreground">
                    Dir: {overview.backup_dir}
                  </p>
                </div>
              </div>
              <StatusPill
                label={`${overview.backups.length} backup file(s)`}
                tone={overview.backups.length > 0 ? "success" : "neutral"}
              />
            </div>

            {overview.backups.length === 0 ? (
              <p className="rounded-md border border-border bg-surface-subtle/40 p-3 text-xs text-muted-foreground">
                No local backup archives found yet in `{overview.backup_dir}`. Run `scripts/backup_mysql.sh` or scheduled mysqldump to populate encrypted dumps.
              </p>
            ) : (
              <div className="divide-y divide-border rounded-md border border-border bg-background/60 text-xs">
                {overview.backups.map((b) => (
                  <div key={b.filename} className="flex items-center justify-between px-4 py-2">
                    <span className="font-mono font-medium">{b.filename}</span>
                    <span className="font-mono text-muted-foreground">
                      {(b.size_bytes / 1024).toFixed(1)} KB · {formatDateTime(b.modified_at)}
                    </span>
                  </div>
                ))}
              </div>
            )}

            <div className="pt-2">
              <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                Recent Background Jobs ({overview.recent_jobs.length})
              </h3>
              <div className="khata-scroll max-h-56 divide-y divide-border overflow-y-auto rounded-md border border-border bg-background/60 text-xs">
                {overview.recent_jobs.map((j) => (
                  <div key={j.id} className="flex items-center justify-between px-4 py-2">
                    <span className="font-mono font-medium">{j.job_type}</span>
                    <StatusPill
                      label={formatStatus(j.run_status)}
                      tone={j.run_status === "succeeded" ? "success" : "warning"}
                    />
                  </div>
                ))}
              </div>
            </div>
          </section>
        </div>
      )}
    </div>
  );
}
