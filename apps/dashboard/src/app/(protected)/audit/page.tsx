"use client";

import React, { useMemo, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { ShieldAlert, ShieldCheck } from "lucide-react";
import { useTranslations } from "next-intl";

import {
  ApiError,
  apiFetch,
  type AuditEventRecord,
  type AuditVerifyResult,
} from "@/lib/api";
import {
  DataTablePagination,
  NoticeBar,
  PageHeader,
  paginateSlice,
  StatusPill,
  TableSearchInput,
} from "@/components/ui/WorkspacePrimitives";

export default function AuditPage() {
  const t = useTranslations("audit");
  const tCommon = useTranslations("common");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);

  const { data: events = [], isLoading, error } = useQuery<AuditEventRecord[], ApiError>({
    queryKey: ["audit", "events"],
    queryFn: () => apiFetch<AuditEventRecord[]>("/audit/events?limit=250"),
  });

  const filteredEvents = useMemo(() => {
    const term = search.trim().toLowerCase();
    if (!term) return events;
    return events.filter(
      (ev) =>
        ev.action.toLowerCase().includes(term) ||
        ev.actor_role.toLowerCase().includes(term) ||
        ev.entity_type.toLowerCase().includes(term) ||
        String(ev.entity_id).includes(term) ||
        ev.row_hash.toLowerCase().includes(term),
    );
  }, [events, search]);

  const pagedEvents = useMemo(
    () => paginateSlice(filteredEvents, page, pageSize),
    [filteredEvents, page, pageSize],
  );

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

      <div className="khata-sheet overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-surface-subtle/30 px-4 py-2.5">
          <TableSearchInput
            value={search}
            onChange={(v) => {
              setSearch(v);
              setPage(1);
            }}
            placeholder="Search action, role, entity, or hash..."
            ariaLabel="Search audit events"
          />
          <span className="font-mono text-xs text-muted-foreground">
            {filteredEvents.length} event(s)
          </span>
        </div>
        <div className="khata-table-viewport">
        <table className="khata-table khata-table-compact">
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
            ) : pagedEvents.items.length === 0 ? (
              <tr>
                <td colSpan={6} className="py-8 text-center text-xs text-muted-foreground">
                  No audit events matched your search.
                </td>
              </tr>
            ) : (
              pagedEvents.items.map((ev) => (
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
        <DataTablePagination
          page={pagedEvents.currentPage}
          totalPages={pagedEvents.totalPages}
          total={pagedEvents.total}
          pageSize={pageSize}
          onPageChange={setPage}
          onPageSizeChange={(n) => {
            setPageSize(n);
            setPage(1);
          }}
          itemLabel="events"
        />
      </div>
    </div>
  );
}
