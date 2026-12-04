"use client";

import React, { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, FileSpreadsheet, Upload } from "lucide-react";
import { useTranslations } from "next-intl";

import {
  ApiError,
  apiFetch,
  type ColumnMappingRecord,
  type DatasetType,
  type FreshnessStatusRecord,
  type ImportJobDetailRecord,
  type ImportJobRecord,
  type ImportUploadResponse,
  type MappingPreviewResult,
} from "@/lib/api";

const DATASETS: readonly DatasetType[] = [
  "party",
  "contact",
  "invoice",
  "receipt",
  "adjustment",
];

export default function ImportsPage() {
  const t = useTranslations("imports");
  const tCommon = useTranslations("common");
  const queryClient = useQueryClient();

  const [datasetType, setDatasetType] = useState<DatasetType>("invoice");
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [selectedJobId, setSelectedJobId] = useState<number | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [preview, setPreview] = useState<MappingPreviewResult | null>(null);

  useEffect(() => {
    const jobParam = new URLSearchParams(window.location.search).get("job");
    if (jobParam) {
      const parsed = Number.parseInt(jobParam, 10);
      if (Number.isInteger(parsed) && parsed > 0) {
        setSelectedJobId(parsed);
      }
    }
  }, []);

  const { data: freshness } = useQuery<FreshnessStatusRecord, ApiError>({
    queryKey: ["imports", "freshness"],
    queryFn: () => apiFetch<FreshnessStatusRecord>("/imports/freshness"),
  });

  const { data: mappings = [] } = useQuery<ColumnMappingRecord[], ApiError>({
    queryKey: ["imports", "mappings"],
    queryFn: () => apiFetch<ColumnMappingRecord[]>("/imports/mappings"),
  });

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
    mutationFn: async () => {
      if (!selectedFile) throw new Error("Select a .csv or .xlsx file first");
      const form = new FormData();
      form.append("dataset_type", datasetType);
      form.append("file", selectedFile);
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
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const activeMapping = mappings.find(
    (m) => m.dataset_type === datasetType && m.is_active,
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold tracking-tight">{t("title")}</h1>
        {freshness && (
          <div
            className={`inline-flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-semibold ${
              freshness.is_stale
                ? "border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-200"
                : "border-emerald-500/40 bg-emerald-500/10 text-emerald-800 dark:text-emerald-200"
            }`}
          >
            {freshness.is_stale ? (
              <AlertTriangle className="h-3.5 w-3.5" />
            ) : (
              <CheckCircle2 className="h-3.5 w-3.5" />
            )}
            <span>
              {t("freshness")}: {freshness.is_stale ? t("stale") : t("fresh")} ({freshness.reason})
            </span>
          </div>
        )}
      </div>

      {errorMsg && (
        <div className="rounded-lg border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
          {errorMsg}
        </div>
      )}
      {feedback && (
        <div className="rounded-lg border border-primary/30 bg-primary/10 p-3 text-sm text-foreground">
          {feedback}
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-2">
        <section className="rounded-xl border border-border bg-card p-5 space-y-4">
          <div className="flex items-center gap-2 font-semibold">
            <Upload className="h-4 w-4 text-primary" />
            <h2>{t("uploadTitle")}</h2>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-medium text-muted-foreground">
                Dataset Type
              </label>
              <select
                value={datasetType}
                onChange={(e) => setDatasetType(e.target.value as DatasetType)}
                className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm"
              >
                {DATASETS.map((dt) => (
                  <option key={dt} value={dt}>
                    {dt.toUpperCase()}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-muted-foreground">
                BUSY Export (.csv / .xlsx)
              </label>
              <input
                type="file"
                accept=".csv,.xlsx"
                onChange={(e) => setSelectedFile(e.target.files?.[0] ?? null)}
                className="w-full rounded-md border border-border bg-background px-2.5 py-1.5 text-xs"
              />
            </div>
          </div>

          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={!selectedFile || previewMutation.isPending}
              onClick={() => previewMutation.mutate()}
              className="rounded-md border border-border px-3.5 py-2 text-xs font-semibold hover:bg-muted disabled:opacity-50"
            >
              {t("previewBtn")}
            </button>
            <button
              type="button"
              disabled={!selectedFile || uploadMutation.isPending}
              onClick={() => uploadMutation.mutate()}
              className="rounded-md bg-primary px-4 py-2 text-xs font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-50"
            >
              {t("uploadBtn")}
            </button>
          </div>

          {preview && (
            <div className="rounded-lg border border-border bg-background p-3 text-xs space-y-1.5">
              <div className="font-semibold">
                Preview: {preview.valid ? "Valid" : "Issues Detected"} ({preview.sample_valid_count}/
                {preview.sample_rows_checked} sample rows valid)
              </div>
              {preview.missing_columns.length > 0 && (
                <div className="text-destructive">
                  Missing columns: {preview.missing_columns.join(", ")}
                </div>
              )}
              {preview.sample_issues.map((iss, idx) => (
                <div key={idx} className="text-amber-700 dark:text-amber-300">
                  Row {iss.row_number} [{iss.issue_code}]: {iss.details}
                </div>
              ))}
            </div>
          )}
        </section>

        <section className="rounded-xl border border-border bg-card p-5 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 font-semibold">
              <FileSpreadsheet className="h-4 w-4 text-primary" />
              <h2>
                {t("mappingsTitle")} ({datasetType.toUpperCase()} v{activeMapping?.version ?? 1})
              </h2>
            </div>
            {activeMapping?.is_assumed_default && (
              <span className="rounded bg-amber-500/15 px-2 py-0.5 text-[11px] font-semibold text-amber-800 dark:text-amber-200">
                {t("assumedBadge")}
              </span>
            )}
          </div>
          <div className="max-h-52 overflow-y-auto rounded-lg border border-border bg-background p-3 text-xs">
            {activeMapping ? (
              <table className="w-full text-left">
                <thead>
                  <tr className="border-b border-border text-muted-foreground">
                    <th className="py-1">HisabPilot Field</th>
                    <th className="py-1">BUSY Column</th>
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(activeMapping.mapping_json).map(([field, col]) => (
                    <tr key={field} className="border-b border-border/50 last:border-none">
                      <td className="py-1 font-mono">{field}</td>
                      <td className="py-1 font-medium">{col}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <span className="text-muted-foreground">{tCommon("loading")}</span>
            )}
          </div>
        </section>
      </div>

      <section className="rounded-xl border border-border bg-card overflow-x-auto">
        <div className="border-b border-border px-4 py-3 font-semibold text-sm">
          {t("jobsTitle")}
        </div>
        <table className="w-full text-left text-sm">
          <thead className="border-b border-border bg-muted/40 text-xs uppercase text-muted-foreground">
            <tr>
              <th className="px-4 py-2.5">ID</th>
              <th className="px-4 py-2.5">File</th>
              <th className="px-4 py-2.5">Dataset</th>
              <th className="px-4 py-2.5">Status</th>
              <th className="px-4 py-2.5">Rows (OK / Quarantine)</th>
              <th className="px-4 py-2.5">Checksum</th>
            </tr>
          </thead>
          <tbody>
            {jobsLoading ? (
              <tr>
                <td colSpan={6} className="px-4 py-6 text-center text-muted-foreground">
                  {tCommon("loading")}
                </td>
              </tr>
            ) : jobs.length === 0 ? (
              <tr>
                <td colSpan={6} className="px-4 py-6 text-center text-muted-foreground">
                  No import jobs yet.
                </td>
              </tr>
            ) : (
              jobs.map((job) => (
                <tr
                  key={job.id}
                  onClick={() => setSelectedJobId(job.id)}
                  className={`cursor-pointer border-b border-border last:border-none hover:bg-muted/40 ${
                    selectedJobId === job.id ? "bg-muted/60" : ""
                  }`}
                >
                  <td className="px-4 py-2.5 font-mono text-xs">#{job.id}</td>
                  <td className="px-4 py-2.5 font-medium">{job.source_file}</td>
                  <td className="px-4 py-2.5 uppercase text-xs">{job.dataset_type}</td>
                  <td className="px-4 py-2.5 text-xs font-semibold">{job.status}</td>
                  <td className="px-4 py-2.5 text-xs">
                    {job.accepted_rows} / {job.quarantined_rows} (of {job.total_rows})
                  </td>
                  <td className="px-4 py-2.5 font-mono text-xs text-muted-foreground">
                    {job.file_checksum.slice(0, 12)}...
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </section>

      {jobDetail && (
        <section className="rounded-xl border border-border bg-card p-4 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold">
              {t("issuesTitle")} — Job #{jobDetail.id} ({jobDetail.source_file})
            </h2>
            <span className="text-xs text-muted-foreground">
              {jobDetail.issues.length} issue(s)
            </span>
          </div>
          {jobDetail.error_summary && (
            <div className="rounded border border-destructive/40 bg-destructive/10 p-2.5 text-xs text-destructive">
              {jobDetail.error_summary}
            </div>
          )}
          {jobDetail.issues.length > 0 && (
            <div className="max-h-64 overflow-y-auto rounded border border-border">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-border bg-muted/40">
                  <tr>
                    <th className="px-3 py-2">Row</th>
                    <th className="px-3 py-2">Code</th>
                    <th className="px-3 py-2">Details</th>
                  </tr>
                </thead>
                <tbody>
                  {jobDetail.issues.map((iss) => (
                    <tr key={iss.id} className="border-b border-border last:border-none">
                      <td className="px-3 py-2 font-mono">{iss.row_number}</td>
                      <td className="px-3 py-2 font-semibold">{iss.issue_code}</td>
                      <td className="px-3 py-2 text-muted-foreground">{iss.details}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
