"use client";

import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { useTranslations } from "next-intl";

import { ApiError, apiFetch, type UserRecord, type UserRole } from "@/lib/api";
import { ROLE_LABELS } from "@/lib/rbac";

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

  const { register, handleSubmit, reset, formState: { errors } } = useForm<CreateUserValues>({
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
    return (
      <div className="rounded-lg border border-destructive/40 bg-destructive/10 p-4 text-sm text-destructive">
        {error.message}
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold tracking-tight">{t("title")}</h1>

      {errorMsg && (
        <div className="rounded-lg border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
          {errorMsg}
        </div>
      )}

      <form
        onSubmit={handleSubmit((vals) => createMutation.mutate(vals))}
        className="grid gap-3 rounded-xl border border-border bg-card p-5 sm:grid-cols-5"
      >
        <div>
          <input
            {...register("full_name")}
            placeholder={t("fullName")}
            className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm"
          />
          {errors.full_name && <p className="mt-1 text-xs text-destructive">{errors.full_name.message}</p>}
        </div>
        <div>
          <input
            {...register("email")}
            type="email"
            placeholder={t("email")}
            className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm"
          />
          {errors.email && <p className="mt-1 text-xs text-destructive">{errors.email.message}</p>}
        </div>
        <div>
          <select
            {...register("role")}
            className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm"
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
            className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm"
          />
          {errors.password && <p className="mt-1 text-xs text-destructive">{errors.password.message}</p>}
        </div>
        <button
          type="submit"
          disabled={createMutation.isPending}
          className="rounded-md bg-primary px-4 py-2 text-sm font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-50"
        >
          {t("submit")}
        </button>
      </form>

      <div className="overflow-x-auto rounded-xl border border-border bg-card">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-border bg-muted/40 text-xs uppercase text-muted-foreground">
            <tr>
              <th className="px-4 py-3">{t("fullName")}</th>
              <th className="px-4 py-3">{t("email")}</th>
              <th className="px-4 py-3">{t("role")}</th>
              <th className="px-4 py-3">{tCommon("status")}</th>
              <th className="px-4 py-3 text-right">Action</th>
            </tr>
          </thead>
          <tbody>
            {isLoading ? (
              <tr>
                <td colSpan={5} className="px-4 py-6 text-center text-muted-foreground">
                  {tCommon("loading")}
                </td>
              </tr>
            ) : (
              users.map((u) => (
                <tr key={u.id} className="border-b border-border last:border-none">
                  <td className="px-4 py-3 font-medium">{u.full_name}</td>
                  <td className="px-4 py-3 text-muted-foreground">{u.email}</td>
                  <td className="px-4 py-3">{ROLE_LABELS[u.role]}</td>
                  <td className="px-4 py-3">
                    <span
                      className={`rounded-full px-2 py-0.5 text-xs font-medium ${
                        u.is_active
                          ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
                          : "bg-muted text-muted-foreground"
                      }`}
                    >
                      {u.is_active ? tCommon("active") : tCommon("inactive")}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-right">
                    <button
                      type="button"
                      onClick={() =>
                        toggleActiveMutation.mutate({ id: u.id, is_active: !u.is_active })
                      }
                      className="rounded border border-border px-2.5 py-1 text-xs hover:bg-muted"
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
