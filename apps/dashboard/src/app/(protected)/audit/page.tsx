"use client";

import React from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { ShieldAlert, ShieldCheck } from "lucide-react";
import { useTranslations } from "next-intl";

import {
  ApiError,
  apiFetch,
  type AuditEventRecord,
  type AuditVerifyResult,
} from "@/lib/api";

export default function AuditPage() {
  const t = useTranslations("audit");
  const tCommon = useTranslations("common");

  const { data: events = [], isLoading, error } = useQuery<AuditEventRecord[], ApiError>({
    queryKey: ["audit", "events"],
    queryFn: () => apiFetch<AuditEventRecord[]>("/audit/events?limit=50"),
  });

  const verifyMutation = useMutation({
    mutationFn: () => apiFetch<AuditVerifyResult>("/audit/verify"),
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
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold tracking-tight">{t("title")}</h1>
        <button
          type="button"
          onClick={() => verifyMutation.mutate()}
          disabled={verifyMutation.isPending}
          className="rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-50"
        >
          {t("verifyChain")}
        </button>
      </div>

      {verifyMutation.data && (
        <div
          className={`flex items-center gap-2 rounded-lg border px-4 py-3 text-sm font-medium ${
            verifyMutation.data.valid
              ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-800 dark:text-emerald-200"
              : "border-destructive/40 bg-destructive/10 text-destructive"
          }`}
        >
          {verifyMutation.data.valid ? (
            <ShieldCheck className="h-4 w-4" />
          ) : (
            <ShieldAlert className="h-4 w-4" />
          )}
          <span>
            {verifyMutation.data.valid ? t("chainValid") : t("chainInvalid")} (
            {verifyMutation.data.checked_count} events)
            {verifyMutation.data.reason ? ` — ${verifyMutation.data.reason}` : ""}
          </span>
        </div>
      )}

      <div className="overflow-x-auto rounded-xl border border-border bg-card">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-border bg-muted/40 text-xs uppercase text-muted-foreground">
            <tr>
              <th className="px-4 py-3">{t("seq")}</th>
              <th className="px-4 py-3">{t("action")}</th>
              <th className="px-4 py-3">{t("actor")}</th>
              <th className="px-4 py-3">{t("entity")}</th>
              <th className="px-4 py-3">{t("hash")}</th>
              <th className="px-4 py-3">{t("time")}</th>
            </tr>
          </thead>
          <tbody>
            {isLoading ? (
              <tr>
                <td colSpan={6} className="px-4 py-6 text-center text-muted-foreground">
                  {tCommon("loading")}
                </td>
              </tr>
            ) : (
              events.map((ev) => (
                <tr key={ev.id} className="border-b border-border last:border-none">
                  <td className="px-4 py-3 font-mono text-xs">{ev.seq}</td>
                  <td className="px-4 py-3 font-medium">{ev.action}</td>
                  <td className="px-4 py-3 text-muted-foreground">{ev.actor_role}</td>
                  <td className="px-4 py-3 text-muted-foreground">
                    {ev.entity_type}#{ev.entity_id}
                  </td>
                  <td className="px-4 py-3 font-mono text-xs text-muted-foreground">
                    {ev.row_hash.slice(0, 12)}...
                  </td>
                  <td className="px-4 py-3 text-xs text-muted-foreground">
                    {new Date(ev.created_at).toISOString()}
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
