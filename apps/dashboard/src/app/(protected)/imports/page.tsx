"use client";

import React, { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, FileSpreadsheet, Save, Upload } from "lucide-react";
import { useTranslations } from "next-intl";

import {
  ApiError,
  apiFetch,
  type AuthStatus,
  type ColumnMappingRecord,
  type DatasetType,
  type FreshnessStatusRecord,
  type ImportJobDetailRecord,
  type ImportJobRecord,
  type ImportUploadResponse,
  type MappingPreviewResult,
} from "@/lib/api";
import { formatDateTime, formatStatus } from "@/lib/format";
import {
  DataTablePagination,
  NoticeBar,
  PageHeader,
  paginateSlice,
  StatusPill,
  TableSearchInput,
  TableSkeleton,
} from "@/components/ui/WorkspacePrimitives";

const DATASETS: readonly DatasetType[] = [
  "party",
  "contact",
  "invoice",
  "receipt",
  "adjustment",
];

export default function ImportsPage() {
  const t = useTranslations("imports");
  const queryClient = useQueryClient();

  const [datasetType, setDatasetType] = useState<DatasetType>("invoice");
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [selectedJobId, setSelectedJobId] = useState<number | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [preview, setPreview] = useState<MappingPreviewResult | null>(null);
  const [draftMapping, setDraftMapping] = useState<Record<string, string>>({});
  const [mappingNotes, setMappingNotes] = useState("Verified against BUSY export headers");
  const [jobPage, setJobPage] = useState(1);
  const [jobPageSize, setJobPageSize] = useState(10);
  const [issueSearch, setIssueSearch] = useState("");
  const [issuePage, setIssuePage] = useState(1);
  const [issuePageSize, setIssuePageSize] = useState(15);

  useEffect(() => {
    const jobParam = new URLSearchParams(window.location.search).get("job");
    if (jobParam) {
      const parsed = Number.parseInt(jobParam, 10);
      if (Number.isInteger(parsed) && parsed > 0) {
        setSelectedJobId(parsed);
      }
    }
  }, []);

  const { data: auth } = useQuery<AuthStatus>({
    queryKey: ["auth", "me"],
    queryFn: () => apiFetch<AuthStatus>("/auth/me"),
  });
  const canManageImports = Boolean(
    auth && ["owner_admin", "accounts_manager"].includes(auth.user.role),
  );

  const { data: freshness } = useQuery<FreshnessStatusRecord, ApiError>({
    queryKey: ["imports", "freshness"],
    queryFn: () => apiFetch<FreshnessStatusRecord>("/imports/freshness"),
  });

  const { data: mappings = [] } = useQuery<ColumnMappingRecord[], ApiError>({
    queryKey: ["imports", "mappings"],
    queryFn: () => apiFetch<ColumnMappingRecord[]>("/imports/mappings"),
  });

  const datasetMappings = mappings.filter((m) => m.dataset_type === datasetType);
  const activeMapping =
    datasetMappings.find((m) => m.is_active) ?? datasetMappings[0] ?? null;

  useEffect(() => {
    if (activeMapping) {
      setDraftMapping({ ...activeMapping.mapping_json });
    }
  }, [activeMapping?.id, datasetType]); // eslint-disable-line react-hooks/exhaustive-deps

  const { data: jobs = [], isLoading: jobsLoading } = useQuery<ImportJobRecord[], ApiError>({
    queryKey: ["imports", "jobs"],
    queryFn: () => apiFetch<ImportJobRecord[]>("/imports"),
  });

  const { data: jobDetail } = useQuery<ImportJobDetailRecord, ApiError>({
    queryKey: ["imports", "job", selectedJobId],
    queryFn: () => apiFetch<ImportJobDetailRecord>(`/imports/${selectedJobId}`),
    enabled: selectedJobId !== null,
  });

  const previewMutation = useMutation({
    mutationFn: async (useDraftMapping: boolean) => {
      if (!selectedFile) throw new Error("Select a .csv or .xlsx file first");
      const form = new FormData();
      form.append("dataset_type", datasetType);
      form.append("file", selectedFile);
      if (useDraftMapping && Object.keys(draftMapping).length > 0) {
        form.append("mapping_json", JSON.stringify(draftMapping));
      }
      return apiFetch<MappingPreviewResult>("/imports/mappings/preview", {
        method: "POST",
        body: form,
      });
    },
    onSuccess: (res) => {
      setErrorMsg(null);
      setPreview(res);
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const saveMappingMutation = useMutation({
    mutationFn: () =>
      apiFetch<ColumnMappingRecord>("/imports/mappings", {
        method: "POST",
        body: JSON.stringify({
          dataset_type: datasetType,
          mapping_json: draftMapping,
          notes: mappingNotes.trim() || null,
          activate: true,
        }),
      }),
    onSuccess: (res) => {
      setErrorMsg(null);
      setFeedback(`Saved & activated ${datasetType.toUpperCase()} mapping v${res.version}.`);
      void queryClient.invalidateQueries({ queryKey: ["imports", "mappings"] });
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const activateMappingMutation = useMutation({
    mutationFn: (mappingId: number) =>
      apiFetch<ColumnMappingRecord>(`/imports/mappings/${mappingId}/activate`, {
        method: "POST",
      }),
    onSuccess: (res) => {
      setErrorMsg(null);
      setFeedback(`Switched active ${datasetType.toUpperCase()} mapping to v${res.version}.`);
      void queryClient.invalidateQueries({ queryKey: ["imports", "mappings"] });
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const uploadMutation = useMutation({
    mutationFn: async () => {
      if (!selectedFile) throw new Error("Select a .csv or .xlsx file first");
      const form = new FormData();
      form.append("dataset_type", datasetType);
      form.append("auto_process", "true");
      form.append("file", selectedFile);
      return apiFetch<ImportUploadResponse>("/imports/upload", {
        method: "POST",
        body: form,
      });
    },
    onSuccess: (res) => {
      setErrorMsg(null);
      setFeedback(
        res.duplicate_detected
          ? `Duplicate file skipped (already imported as job #${res.job.id}).`
          : `Import #${res.job.id} ${res.job.status}: ${res.job.accepted_rows} accepted, ${res.job.quarantined_rows} quarantined.`,
      );
      setSelectedJobId(res.job.id);
      void queryClient.invalidateQueries({ queryKey: ["imports"] });
      void queryClient.invalidateQueries({ queryKey: ["reports"] });
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="BUSY Accounting Ingestion"
        title={t("title")}
        subtitle="Upload CSV/XLSX exports, run the interactive header mapping wizard with live preview, and inspect quarantined rows."
        actions={
          freshness && (
            <StatusPill
              label={`${t("freshness")}: ${freshness.is_stale ? t("stale") : t("fresh")} (${freshness.reason})`}
              tone={freshness.is_stale ? "warning" : "success"}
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

      <div className="grid gap-6 lg:grid-cols-12">
        <section className="khata-sheet space-y-4 p-5 lg:col-span-5">
          <div className="flex items-center gap-2 font-semibold">
            <Upload className="h-4 w-4 text-primary" />
            <h2 className="text-sm font-bold tracking-tight">{t("uploadTitle")}</h2>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label
                htmlFor="import-dataset-type"
                className="mb-1 block text-xs font-medium text-muted-foreground"
              >
                Dataset Type
              </label>
              <select
                id="import-dataset-type"
                value={datasetType}
                onChange={(e) => {
                  setDatasetType(e.target.value as DatasetType);
                  setPreview(null);
                }}
                className="khata-input w-full text-xs"
              >
                {DATASETS.map((dt) => (
                  <option key={dt} value={dt}>
                    {dt.toUpperCase()}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label
                htmlFor="import-file-input"
                className="mb-1 block text-xs font-medium text-muted-foreground"
              >
                BUSY Export (.csv / .xlsx)
              </label>
              <input
                id="import-file-input"
                type="file"
                accept=".csv,.xlsx"
                onChange={(e) => {
                  setSelectedFile(e.target.files?.[0] ?? null);
                  setPreview(null);
                }}
                className="khata-input w-full py-1 text-xs"
              />
            </div>
          </div>

          {selectedFile && (
            <div className="rounded-md border border-border bg-surface-subtle/50 px-3 py-2 text-xs text-muted-foreground">
              Selected: <strong className="text-foreground">{selectedFile.name}</strong> ·{" "}
              {(selectedFile.size / 1024).toFixed(1)} KB
            </div>
          )}

          {canManageImports ? (
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                disabled={!selectedFile || previewMutation.isPending}
                onClick={() => previewMutation.mutate(true)}
                className="khata-btn-outline"
              >
                {previewMutation.isPending ? "Checking..." : t("previewBtn")}
              </button>
              <button
                type="button"
                disabled={!selectedFile || uploadMutation.isPending}
                onClick={() => uploadMutation.mutate()}
                className="khata-btn-primary"
              >
                {uploadMutation.isPending ? "Importing..." : t("uploadBtn")}
              </button>
            </div>
          ) : (
            <div className="text-xs text-muted-foreground">
              Read-only view: Owner Admin or Accounts Manager role is required to upload or modify mappings.
            </div>
          )}

          {preview && (
            <div className="rounded-md border border-border bg-surface-subtle/40 p-3 text-xs space-y-2">
              <div className="flex items-center justify-between font-semibold">
                <span>
                  Preview: {preview.valid ? "Valid Headers & Sample" : "Issues Detected"} (
                  {preview.sample_valid_count}/{preview.sample_rows_checked} sample rows)
                </span>
                <StatusPill
                  label={preview.valid ? "Ready" : "Check Columns"}
                  tone={preview.valid ? "success" : "warning"}
                />
              </div>
              {preview.detected_headers.length > 0 && (
                <div className="text-[11px] text-muted-foreground">
                  Detected headers ({preview.detected_headers.length}):{" "}
                  <span className="font-mono text-foreground">
                    {preview.detected_headers.join(", ")}
                  </span>
                </div>
              )}
              {preview.missing_columns.length > 0 && (
                <div className="text-destructive font-medium">
                  Missing columns: {preview.missing_columns.join(", ")}
                </div>
              )}
              {preview.sample_issues.map((iss, idx) => (
                <div key={idx} className="text-amber-800 dark:text-amber-300">
                  Row {iss.row_number} [{iss.issue_code}]: {iss.details}
                </div>
              ))}
            </div>
          )}
        </section>

        {/* Mapping Wizard with Preview & Version Control */}
        <section className="khata-sheet p-5 space-y-3 lg:col-span-7">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3">
            <div className="flex items-center gap-2 font-semibold">
              <FileSpreadsheet className="h-4 w-4 text-primary" />
              <h2 className="text-sm font-bold tracking-tight">
                Mapping Wizard — {datasetType.toUpperCase()} (v{activeMapping?.version ?? 1})
              </h2>
            </div>
            <div className="flex items-center gap-2">
              {activeMapping?.is_assumed_default && (
                <StatusPill label={t("assumedBadge")} tone="warning" />
              )}
              {datasetMappings.length > 1 && canManageImports && (
                <select
                  aria-label="Switch mapping version"
                  value={activeMapping?.id ?? ""}
                  onChange={(e) => activateMappingMutation.mutate(Number(e.target.value))}
                  className="khata-input py-1 text-xs"
                >
                  {datasetMappings.map((m) => (
                    <option key={m.id} value={m.id}>
                      v{m.version} {m.is_active ? "(Active)" : "(Rollback)"}
                    </option>
                  ))}
                </select>
              )}
            </div>
          </div>

          <div className="max-h-60 overflow-y-auto rounded-md border border-border bg-background/60">
            <datalist id="detected-busy-headers">
              {(preview?.detected_headers ?? []).map((h) => (
                <option key={h} value={h} />
              ))}
            </datalist>
            <table className="khata-table">
              <thead>
                <tr>
                  <th>HisabPilot Field</th>
                  <th>BUSY Export Column</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(draftMapping).map(([field, col]) => (
                  <tr key={field}>
                    <td className="font-mono text-xs font-medium">{field}</td>
                    <td>
                      <input
                        type="text"
                        list="detected-busy-headers"
                        aria-label={`Column for ${field}`}
                        readOnly={!canManageImports}
                        value={col}
                        onChange={(e) =>
                          setDraftMapping((prev) => ({ ...prev, [field]: e.target.value }))
                        }
                        className="khata-input w-full py-1 text-xs"
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {canManageImports && (
            <div className="flex flex-wrap items-center gap-2 pt-1">
              <input
                type="text"
                aria-label="Mapping version notes"
                value={mappingNotes}
                onChange={(e) => setMappingNotes(e.target.value)}
                placeholder="Mapping notes..."
                className="khata-input min-w-[200px] flex-1 py-1 text-xs"
              />
              {selectedFile && (
                <button
                  type="button"
                  disabled={previewMutation.isPending}
                  onClick={() => previewMutation.mutate(true)}
                  className="khata-btn-outline text-xs"
                >
                  Preview Mapping
                </button>
              )}
              <button
                type="button"
                disabled={saveMappingMutation.isPending || Object.keys(draftMapping).length === 0}
                onClick={() => saveMappingMutation.mutate()}
                className="khata-btn-primary text-xs"
              >
                <Save className="h-3.5 w-3.5" />
                Save &amp; Activate v{(activeMapping?.version ?? 0) + 1}
              </button>
            </div>
          )}
        </section>
      </div>

      {/* Job History Table */}
      <section className="khata-sheet overflow-hidden">
        <div className="flex items-center justify-between border-b border-border px-5 py-3">
          <h2 className="text-sm font-bold tracking-tight">{t("jobsTitle")}</h2>
          <span className="font-mono text-xs text-muted-foreground">{jobs.length} job(s)</span>
        </div>
        <div className="khata-table-viewport">
        <table className="khata-table khata-table-compact">
          <thead>
            <tr>
              <th>Job</th>
              <th>Source File</th>
              <th>Dataset</th>
              <th>Status</th>
              <th className="text-right">Accepted / Quarantined</th>
              <th>Checksum</th>
              <th>Imported</th>
            </tr>
          </thead>
          <tbody>
            {jobsLoading ? (
              <TableSkeleton rows={5} cols={7} />
            ) : jobs.length === 0 ? (
              <tr>
                <td colSpan={7} className="py-8 text-center text-xs text-muted-foreground">
                  No import jobs recorded yet.
                </td>
              </tr>
            ) : (
              paginateSlice(jobs, jobPage, jobPageSize).items.map((job) => (
                <tr
                  key={job.id}
                  tabIndex={0}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      setSelectedJobId(job.id);
                      setIssuePage(1);
                    }
                  }}
                  onClick={() => {
                    setSelectedJobId(job.id);
                    setIssuePage(1);
                  }}
                  className={`cursor-pointer ${
                    selectedJobId === job.id
                      ? "bg-primary/[0.07] shadow-[inset_3px_0_0_hsl(var(--primary))]"
                      : ""
                  }`}
                >
                  <td className="font-mono text-xs font-semibold">#{job.id}</td>
                  <td className="font-medium text-foreground">{job.source_file}</td>
                  <td className="font-mono text-xs uppercase">{job.dataset_type}</td>
                  <td>
                    <StatusPill
                      label={formatStatus(job.status)}
                      tone={
                        job.status === "completed"
                          ? "success"
                          : job.status === "failed"
                            ? "danger"
                            : "warning"
                      }
                    />
                  </td>
                  <td className="ledger-nums text-right font-mono text-xs">
                    {job.accepted_rows} / {job.quarantined_rows} (of {job.total_rows})
                  </td>
                  <td className="font-mono text-xs text-muted-foreground">
                    {job.file_checksum.slice(0, 12)}…
                  </td>
                  <td className="font-mono text-[11px] text-muted-foreground">
                    {formatDateTime(job.created_at)}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
        </div>
        {jobs.length > 0 && (
          <DataTablePagination
            page={Math.min(jobPage, Math.max(1, Math.ceil(jobs.length / jobPageSize)))}
            totalPages={Math.max(1, Math.ceil(jobs.length / jobPageSize))}
            total={jobs.length}
            pageSize={jobPageSize}
            onPageChange={setJobPage}
            onPageSizeChange={(n) => {
              setJobPageSize(n);
              setJobPage(1);
            }}
            itemLabel="jobs"
          />
        )}
      </section>

      {/* Source File Info & Row-Level Error Inspector */}
      {jobDetail && (
        <section className="khata-sheet p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3">
            <div>
              <h2 className="text-sm font-bold tracking-tight">
                {t("issuesTitle")} — Job #{jobDetail.id}
              </h2>
              <p className="font-mono text-xs text-muted-foreground">
                Source: {jobDetail.source_file} · Mapping v{jobDetail.mapping_version} · SHA-256:{" "}
                {jobDetail.file_checksum}
              </p>
            </div>
            <div className="flex items-center gap-2 text-xs">
              <StatusPill
                label={`${jobDetail.issues.length} row issue(s)`}
                tone={jobDetail.issues.length > 0 ? "warning" : "success"}
              />
            </div>
          </div>

          <div className="grid gap-3 text-xs sm:grid-cols-4">
            <div className="rounded-md border border-border bg-surface-subtle/40 p-3">
              <div className="text-[10px] font-semibold uppercase text-muted-foreground">
                Rows Summary
              </div>
              <div className="ledger-nums mt-1 font-mono font-bold">
                {jobDetail.accepted_rows} OK · {jobDetail.quarantined_rows} Quar ·{" "}
                {jobDetail.rejected_rows} Rej
              </div>
            </div>
            <div className="rounded-md border border-border bg-surface-subtle/40 p-3">
              <div className="text-[10px] font-semibold uppercase text-muted-foreground">
                Started
              </div>
              <div className="mt-1 font-mono">{formatDateTime(jobDetail.started_at)}</div>
            </div>
            <div className="rounded-md border border-border bg-surface-subtle/40 p-3">
              <div className="text-[10px] font-semibold uppercase text-muted-foreground">
                Finished
              </div>
              <div className="mt-1 font-mono">{formatDateTime(jobDetail.finished_at)}</div>
            </div>
            <div className="rounded-md border border-border bg-surface-subtle/40 p-3">
              <div className="text-[10px] font-semibold uppercase text-muted-foreground">
                Outcome
              </div>
              <div className="mt-1 flex items-center gap-1.5 font-semibold">
                {jobDetail.status === "completed" && (
                  <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                )}
                <span>{formatStatus(jobDetail.status)}</span>
              </div>
            </div>
          </div>

          {jobDetail.error_summary && (
            <div className="rounded border border-destructive/40 bg-destructive/10 p-3 text-xs text-destructive">
              {jobDetail.error_summary}
            </div>
          )}

          {jobDetail.issues.length > 0 && (() => {
            const term = issueSearch.trim().toLowerCase();
            const filteredIssues = term
              ? jobDetail.issues.filter(
                  (iss) =>
                    String(iss.row_number).includes(term) ||
                    iss.issue_code.toLowerCase().includes(term) ||
                    iss.details.toLowerCase().includes(term),
                )
              : jobDetail.issues;
            const pagedIssues = paginateSlice(filteredIssues, issuePage, issuePageSize);
            return (
              <div className="overflow-hidden rounded-md border border-border">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-surface-subtle/30 px-3 py-2">
                  <TableSearchInput
                    value={issueSearch}
                    onChange={(v) => {
                      setIssueSearch(v);
                      setIssuePage(1);
                    }}
                    placeholder="Filter row issues by row #, code, or message..."
                    ariaLabel="Search import row issues"
                  />
                  <span className="font-mono text-[11px] text-muted-foreground">
                    {filteredIssues.length} matching issue(s)
                  </span>
                </div>
                <div className="khata-table-viewport max-h-80">
                  <table className="khata-table khata-table-compact">
                    <thead>
                      <tr>
                        <th>Row</th>
                        <th>Code</th>
                        <th>Details</th>
                        <th>Raw Payload</th>
                      </tr>
                    </thead>
                    <tbody>
                      {pagedIssues.items.map((iss) => (
                        <tr key={iss.id}>
                          <td className="font-mono text-xs">{iss.row_number}</td>
                          <td className="font-mono text-xs font-semibold">{iss.issue_code}</td>
                          <td className="text-xs text-muted-foreground">{iss.details}</td>
                          <td className="max-w-md truncate font-mono text-[11px] text-muted-foreground">
                            {iss.raw_row_json ? JSON.stringify(iss.raw_row_json) : "—"}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <DataTablePagination
                  page={pagedIssues.currentPage}
                  totalPages={pagedIssues.totalPages}
                  total={pagedIssues.total}
                  pageSize={issuePageSize}
                  onPageChange={setIssuePage}
                  onPageSizeChange={(n) => {
                    setIssuePageSize(n);
                    setIssuePage(1);
                  }}
                  itemLabel="issues"
                />
              </div>
            );
          })()}
        </section>
      )}
    </div>
  );
}
