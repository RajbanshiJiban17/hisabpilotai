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
import { NoticeBar, PageHeader, StatusPill } from "@/components/ui/WorkspacePrimitives";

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
    return <NoticeBar tone="danger">{error.message}</NoticeBar>;
  }

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Append-Only Hash Chain"
        title={t("title")}
        subtitle="Cryptographically chained operational log across imports, reconciliations, policy edits, suppressions, and approvals."
        actions={
          <button
            type="button"
            onClick={() => verifyMutation.mutate()}
            disabled={verifyMutation.isPending}
            className="khata-btn-primary"
          >
            <ShieldCheck className="h-3.5 w-3.5" />
            {t("verifyChain")}
          </button>
        }
      />

      {verifyMutation.data && (
        <NoticeBar tone={verifyMutation.data.valid ? "success" : "danger"}>
          <div className="flex items-center gap-2">
            {verifyMutation.data.valid ? (
              <ShieldCheck className="h-4 w-4 shrink-0" />
            ) : (
              <ShieldAlert className="h-4 w-4 shrink-0" />
            )}
            <span>
              {verifyMutation.data.valid ? t("chainValid") : t("chainInvalid")} (
              {verifyMutation.data.checked_count} events)
              {verifyMutation.data.reason ? ` — ${verifyMutation.data.reason}` : ""}
            </span>
          </div>
        </NoticeBar>
      )}

      <div className="khata-sheet overflow-x-auto">
        <table className="khata-table">
          <thead>
            <tr>
              <th>{t("seq")}</th>
              <th>{t("action")}</th>
              <th>{t("actor")}</th>
              <th>{t("entity")}</th>
              <th>{t("hash")}</th>
              <th>{t("time")}</th>
            </tr>
          </thead>
          <tbody>
            {isLoading ? (
              <tr>
                <td colSpan={6} className="py-8 text-center text-xs text-muted-foreground">
                  {tCommon("loading")}
                </td>
              </tr>
            ) : (
              events.map((ev) => (
                <tr key={ev.id}>
                  <td className="ledger-nums font-mono text-xs text-muted-foreground">#{ev.seq}</td>
                  <td className="font-semibold text-foreground">{ev.action}</td>
                  <td>
                    <StatusPill label={ev.actor_role} tone="neutral" />
                  </td>
                  <td className="font-mono text-xs text-muted-foreground">
                    {ev.entity_type}#{ev.entity_id}
                  </td>
                  <td className="font-mono text-xs text-muted-foreground">
                    {ev.row_hash.slice(0, 14)}…
                  </td>
                  <td className="font-mono text-xs text-muted-foreground">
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
