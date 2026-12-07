"use client";

import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { useTranslations } from "next-intl";

import { ApiError, apiFetch, type UserRecord, type UserRole } from "@/lib/api";
import { ROLE_LABELS } from "@/lib/rbac";
import { NoticeBar, PageHeader, StatusPill } from "@/components/ui/WorkspacePrimitives";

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

export default function UsersPage() {
  const t = useTranslations("users");
  const tCommon = useTranslations("common");
  const queryClient = useQueryClient();
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const { data: users = [], isLoading, error } = useQuery<UserRecord[], ApiError>({
    queryKey: ["users"],
    queryFn: () => apiFetch<UserRecord[]>("/users"),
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
      reset();
      void queryClient.invalidateQueries({ queryKey: ["users"] });
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const toggleActiveMutation = useMutation({
    mutationFn: ({ id, is_active }: { id: number; is_active: boolean }) =>
      apiFetch<UserRecord>(`/users/${id}`, {
        method: "PATCH",
        body: JSON.stringify({ is_active }),
      }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["users"] }),
    onError: (err: Error) => setErrorMsg(err.message),
  });

  if (error) {
    return <NoticeBar tone="danger">{error.message}</NoticeBar>;
  }

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Access & Role Governance"
        title={t("title")}
        subtitle="Manage workspace operators across Owner, Accounts Manager, Staff, Supervisor Approver, and Read-only roles."
      />

      {errorMsg && <NoticeBar tone="danger">{errorMsg}</NoticeBar>}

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
          <select {...register("role")} className="khata-input w-full text-xs">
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
              <tr>
                <td colSpan={5} className="py-8 text-center text-xs text-muted-foreground">
                  {tCommon("loading")}
                </td>
              </tr>
            ) : (
              users.map((u) => (
                <tr key={u.id}>
                  <td className="font-semibold">{u.full_name}</td>
                  <td className="font-mono text-xs text-muted-foreground">{u.email}</td>
                  <td>{ROLE_LABELS[u.role]}</td>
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
                        toggleActiveMutation.mutate({ id: u.id, is_active: !u.is_active })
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
    </div>
  );
}
