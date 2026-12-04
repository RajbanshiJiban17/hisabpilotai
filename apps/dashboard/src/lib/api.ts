export type UserRole =
  | "owner_admin"
  | "accounts_manager"
  | "accounts_staff"
  | "supervisor_approver"
  | "readonly_viewer";

export type DataMode = "demo" | "shadow" | "live";
export type SendMode = "dry_run" | "sandbox" | "live";

export interface UserSession {
  id: number;
  company_id: number;
  company_name: string;
  email: string;
  full_name: string;
  role: UserRole;
  is_active: boolean;
  totp_enabled: boolean;
  data_mode: DataMode;
  send_mode: SendMode;
  go_live_approved: boolean;
  timezone: string;
  currency: string;
}

export interface AuthStatus {
  authenticated: boolean;
  user: UserSession;
  csrf_token: string;
  expires_at: string;
}

export interface UserRecord {
  id: number;
  company_id: number;
  email: string;
  full_name: string;
  role: UserRole;
  is_active: boolean;
  failed_login_attempts: number;
  locked_until: string | null;
  last_login_at: string | null;
  totp_enabled: boolean;
  created_at: string;
  updated_at: string;
}

export interface AuditEventRecord {
  id: number;
  company_id: number;
  seq: number;
  actor_user_id: number | null;
  actor_role: string;
  request_id: string;
  action: string;
  entity_type: string;
  entity_id: string;
  before_json: Record<string, unknown> | null;
  after_json: Record<string, unknown> | null;
  prev_hash: string;
  row_hash: string;
  created_at: string;
}

export interface AuditVerifyResult {
  company_id: number;
  valid: boolean;
  checked_count: number;
  broken_seq: number | null;
  reason: string | null;
}

export type DatasetType = "party" | "invoice" | "receipt" | "adjustment" | "contact";

export interface ImportJobRecord {
  id: number;
  company_id: number;
  source_file: string;
  file_checksum: string;
  dataset_type: DatasetType;
  mapping_version: number;
  total_rows: number;
  accepted_rows: number;
  rejected_rows: number;
  quarantined_rows: number;
  status: string;
  error_summary: string | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
}

export interface ImportRowIssueRecord {
  id: number;
  import_job_id: number;
  row_number: number;
  issue_code: string;
  details: string;
  raw_row_json: Record<string, unknown> | null;
  resolution_status: string;
  created_at: string;
}

export interface ImportJobDetailRecord extends ImportJobRecord {
  issues: ImportRowIssueRecord[];
}

export interface ImportUploadResponse {
  job: ImportJobRecord;
  duplicate_detected: boolean;
}

export interface ColumnMappingRecord {
  id: number;
  company_id: number;
  dataset_type: DatasetType;
  version: number;
  is_active: boolean;
  is_assumed_default: boolean;
  notes: string | null;
  mapping_json: Record<string, string>;
  created_at: string;
}

export interface MappingPreviewResult {
  valid: boolean;
  detected_headers: string[];
  missing_columns: string[];
  sample_rows_checked: number;
  sample_valid_count: number;
  sample_issues: Array<{ row_number: number; issue_code: string; details: string }>;
}

export interface FreshnessStatusRecord {
  company_id: number;
  is_stale: boolean;
  reason: string;
  timezone: string;
  expected_sync_time: string;
  stale_after_hours: number;
  last_successful_import_at: string | null;
  last_agent_heartbeat_at: string | null;
  next_scheduled_sync_at: string;
  hours_since_last_sync: number | null;
}

function getCookie(name: string): string | null {
  if (typeof document === "undefined") return null;
  const parts = document.cookie.split("; ");
  for (const part of parts) {
    const idx = part.indexOf("=");
    if (idx > 0 && part.slice(0, idx) === name) {
      return decodeURIComponent(part.slice(idx + 1));
    }
  }
  return null;
}

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

const API_PREFIX = process.env.NEXT_PUBLIC_API_URL || "/api/v1";

export async function apiFetch<T>(
  path: string,
  options: RequestInit = {},
  retryOn401 = true,
): Promise<T> {
  const method = (options.method || "GET").toUpperCase();
  const headers = new Headers(options.headers || {});
  if (!headers.has("Content-Type") && options.body && !(options.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }

  if (["POST", "PUT", "PATCH", "DELETE"].includes(method)) {
    const csrf = getCookie("hp_csrf");
    if (csrf) {
      headers.set("X-CSRF-Token", csrf);
    }
  }

  const res = await fetch(`${API_PREFIX}${path}`, {
    ...options,
    method,
    headers,
    credentials: "include",
  });

  if (res.status === 401 && retryOn401 && !path.startsWith("/auth/")) {
    const refreshRes = await fetch(`${API_PREFIX}/auth/refresh`, {
      method: "POST",
      headers: {
        "X-CSRF-Token": getCookie("hp_csrf") || "",
      },
      credentials: "include",
    });
    if (refreshRes.ok) {
      return apiFetch<T>(path, options, false);
    }
  }

  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const body = (await res.json()) as { detail?: string };
      if (body.detail) detail = body.detail;
    } catch {
      // ignore non-JSON error payload
    }
    throw new ApiError(detail, res.status);
  }

  if (res.status === 204) {
    return undefined as T;
  }
  return (await res.json()) as T;
}
