"use client";

import React from "react";
import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";

import { apiFetch, type AuthStatus } from "@/lib/api";
import { ROLE_LABELS } from "@/lib/rbac";

export default function OverviewPage() {
  const t = useTranslations("overview");
  const tCommon = useTranslations("common");
  const { data } = useQuery<AuthStatus>({
    queryKey: ["auth", "me"],
    queryFn: () => apiFetch<AuthStatus>("/auth/me"),
  });

  if (!data) return null;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">{t("welcome")}</h1>
        <p className="text-sm text-muted-foreground">{data.user.company_name}</p>
      </div>

      <div className="rounded-xl border border-border bg-card p-6">
        <h2 className="text-base font-semibold">{t("foundationReady")}</h2>
        <p className="mt-1 text-sm text-muted-foreground">{t("foundationDesc")}</p>

        <div className="mt-6 grid gap-4 sm:grid-cols-3">
          <div className="rounded-lg border border-border bg-background p-4">
            <div className="text-xs text-muted-foreground">{tCommon("role")}</div>
            <div className="mt-1 font-semibold">{ROLE_LABELS[data.user.role]}</div>
          </div>
          <div className="rounded-lg border border-border bg-background p-4">
            <div className="text-xs text-muted-foreground">{t("timezone")}</div>
            <div className="mt-1 font-semibold">{data.user.timezone}</div>
          </div>
          <div className="rounded-lg border border-border bg-background p-4">
            <div className="text-xs text-muted-foreground">{t("currency")}</div>
            <div className="mt-1 font-semibold">{data.user.currency}</div>
          </div>
        </div>
      </div>
    </div>
  );
}
