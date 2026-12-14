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

export interface PartyContactRecord {
  id: number;
  company_id: number;
  party_id: number;
  contact_name: string | null;
  phone_e164: string | null;
  is_mobile_valid: boolean;
  is_landline: boolean;
  email: string | null;
  preferred_channel: string;
  preferred_language: string;
  consent_status: string;
  opted_out: boolean;
  is_primary: boolean;
  created_at: string;
}

export interface DoNotContactRecord {
  id: number;
  company_id: number;
  party_id: number;
  contact_id: number | null;
  channel: string;
  reason: string;
  review_date: string | null;
  active: boolean;
  created_at: string;
  re_enabled_at: string | null;
}

export interface PartySummaryRecord {
  id: number;
  company_id: number;
  busy_party_code: string;
  display_name: string;
  normalized_name: string;
  segment: string | null;
  credit_limit: string;
  currency: string;
  is_sensitive: boolean;
  account_notes: string | null;
  merged_into_party_id: number | null;
  status: string;
  primary_phone: string | null;
  primary_email: string | null;
  preferred_channel: string | null;
  preferred_language: string | null;
  opted_out: boolean;
  dnc_active: boolean;
  open_invoice_count: number;
  total_outstanding: string;
  unapplied_credit: string;
  created_at: string;
}

export interface PartyMergeReviewRecord {
  id: number;
  company_id: number;
  primary_party_id: number;
  primary_party_code: string;
  primary_party_name: string;
  candidate_party_id: number;
  candidate_party_code: string;
  candidate_party_name: string;
  similarity_score: string;
  status: string;
  reviewed_by_user_id: number | null;
  resolution_reason: string | null;
  reviewed_at: string | null;
  created_at: string;
}

export interface InvoiceRecord {
  id: number;
  company_id: number;
  party_id: number;
  party_code: string;
  party_name: string;
  busy_voucher_key: string;
  invoice_number: string;
  invoice_date: string;
  due_date: string | null;
  due_date_missing: boolean;
  days_overdue: number;
  aging_bucket: string;
  invoice_amount: string;
  busy_pending_amount: string;
  allocated_amount: string;
  linked_adjustment_net: string;
  outstanding_amount: string;
  currency: string;
  reference_number: string | null;
  is_disputed: boolean;
  dispute_reason: string | null;
  status: string;
}

export interface PaymentAllocationRecord {
  id: number;
  payment_id: number;
  invoice_id: number;
  invoice_number: string;
  allocated_amount: string;
  matching_method: string;
  confidence_level: string;
  confidence_score: string;
  notes: string | null;
  status: string;
  created_at: string;
}

export interface PaymentRecord {
  id: number;
  company_id: number;
  party_id: number | null;
  party_code: string | null;
  party_name: string | null;
  busy_receipt_key: string;
  payment_date: string;
  amount: string;
  unallocated_amount: string;
  allocated_amount: string;
  currency: string;
  reference: string | null;
  is_advance: boolean;
  confidence_level: string | null;
  reconciliation_notes: string | null;
  status: string;
  allocations: PaymentAllocationRecord[];
}

export interface AdjustmentRecord {
  id: number;
  company_id: number;
  party_id: number;
  party_code: string;
  party_name: string;
  invoice_id: number | null;
  invoice_number: string | null;
  adjustment_type: string;
  amount: string;
  currency: string;
  adjustment_date: string;
  source_reference: string;
  status: string;
}

export interface PartyNotificationHistoryRecord {
  id: number;
  stage: string;
  channel: string;
  language: string;
  status: string;
  delivery_status: string | null;
  amount_npr_snapshot: string | null;
  invoice_refs_json: string[];
  content_snapshot: string;
  scheduled_at: string;
  sent_at: string | null;
  created_at: string;
}

export interface PartyLedgerTotalsRecord {
  gross_billed: string;
  total_allocated: string;
  linked_credits: string;
  linked_debits: string;
  total_outstanding: string;
  unapplied_credit: string;
}

export interface PartyDetailRecord {
  party: PartySummaryRecord;
  contacts: PartyContactRecord[];
  do_not_contacts: DoNotContactRecord[];
  invoices: InvoiceRecord[];
  payments: PaymentRecord[];
  adjustments: AdjustmentRecord[];
  notifications?: PartyNotificationHistoryRecord[];
  ledger_totals?: PartyLedgerTotalsRecord | null;
}

export interface ReconcileRunRecord {
  processed_payments: number;
  exact_allocations_created: number;
  matched_count: number;
  partial_count: number;
  ambiguous_count: number;
  unmatched_count: number;
  advance_count: number;
  unlinked_adjustments_flagged: number;
}

export interface ExceptionCommentRecord {
  id: number;
  exception_id: number;
  author_user_id: number | null;
  author_name: string | null;
  event_type: string;
  body: string;
  created_at: string;
}

export interface ExceptionItemRecord {
  id: number;
  company_id: number;
  exception_type: string;
  linked_entity_type: string;
  linked_entity_id: string;
  severity: string;
  owner_user_id: number | null;
  owner_name: string | null;
  status: string;
  details: string | null;
  resolution_reason: string | null;
  resolution_notes: string | null;
  escalated: boolean;
  escalated_at: string | null;
  resolved_by_user_id: number | null;
  resolved_at: string | null;
  created_at: string;
  updated_at: string;
  comments: ExceptionCommentRecord[];
}

export interface ReconciliationReportRecord {
  totals: {
    as_of_date: string;
    total_invoices_count: number;
    gross_invoice_amount: string;
    busy_exported_pending_amount: string;
    total_allocations_applied: string;
    total_linked_credits: string;
    total_linked_debits: string;
    computed_net_outstanding: string;
    variance_vs_busy_pending: string;
    total_payments_received: string;
    total_payments_allocated: string;
    total_unapplied_receipts: string;
    total_advance_receipts: string;
    total_unlinked_adjustments: string;
    reconciliation_balanced: boolean;
  };
  party_rows: Array<{
    party_id: number;
    busy_party_code: string;
    display_name: string;
    invoice_count: number;
    gross_invoice_amount: string;
    busy_pending_amount: string;
    allocated_amount: string;
    linked_credit_amount: string;
    linked_debit_amount: string;
    computed_outstanding: string;
    unapplied_payment_amount: string;
    advance_amount: string;
    variance_vs_busy: string;
  }>;
  invoice_rows: Array<{
    invoice_id: number;
    busy_voucher_key: string;
    invoice_number: string;
    party_id: number;
    busy_party_code: string;
    party_name: string;
    invoice_date: string;
    due_date: string | null;
    due_date_missing: boolean;
    days_overdue: number;
    aging_bucket: string;
    invoice_amount: string;
    busy_pending_amount: string;
    allocated_amount: string;
    linked_adjustment_net: string;
    computed_outstanding: string;
    variance_vs_busy: string;
    status: string;
    is_disputed: boolean;
  }>;
}

export interface PolicyRecord {
  id: number;
  company_id: number;
  version: number;
  is_active: boolean;
  rule_config_json: Record<string, unknown>;
  created_by: number | null;
  activated_at: string | null;
  created_at: string;
}

export interface PolicyDiffResponse {
  from_version: number;
  to_version: number;
  changes: Array<{ field: string; old_value: unknown; new_value: unknown }>;
}

export interface HolidayRecord {
  id: number;
  company_id: number;
  holiday_date: string;
  name: string;
  is_recurring: boolean;
}

export interface PolicyStepTrace {
  step_no: number;
  check_name: string;
  passed: boolean;
  outcome: string;
  detail: string;
}

export interface PolicySimulationDecision {
  party_id: number;
  party_code: string;
  party_name: string;
  invoice_id: number | null;
  invoice_number: string | null;
  invoice_refs: string[];
  outstanding_amount: string;
  days_until_due: number | null;
  days_overdue: number | null;
  aging_bucket: string;
  stage: string | null;
  decision: "eligible" | "blocked" | "scheduled" | "approval_required";
  reasons: string[];
  selected_channel: string | null;
  language: string;
  scheduled_for: string | null;
  idempotency_key: string;
  step_trace: PolicyStepTrace[];
}

export interface PolicySimulationResponse {
  as_of_local: string;
  timezone: string;
  policy_version: number;
  calculation_timestamp: string;
  dry_run: boolean;
  summary_counts: Record<string, number>;
  decisions: PolicySimulationDecision[];
}

export interface DueSnapshotResponse {
  company_id: number;
  timezone: string;
  calculation_timestamp: string;
  as_of_date: string;
  total_open_invoices: number;
  bucket_counts: Record<string, number>;
  bucket_totals: Record<string, string>;
}

export interface DeliveryEventRecord {
  id: number;
  notification_id: number;
  provider_name: string;
  provider_reference: string | null;
  webhook_event_id: string | null;
  event_status: string;
  occurred_at: string;
  payload_summary_json: Record<string, unknown>;
}

export interface NotificationRecord {
  id: number;
  company_id: number;
  party_id: number;
  party_name: string | null;
  contact_id: number;
  recipient: string | null;
  policy_decision_id: number;
  invoice_refs_json: string[];
  channel: string;
  stage: string;
  language: string;
  subject_snapshot: string | null;
  content_snapshot: string;
  amount_npr_snapshot: string | null;
  due_date_snapshot: string | null;
  template_id: number | null;
  ai_used: boolean;
  idempotency_key: string;
  priority: number;
  scheduled_at: string;
  status: string;
  delivery_status: string | null;
  provider_name: string | null;
  provider_reference: string | null;
  failure_reason: string | null;
  retry_count: number;
  next_retry_at: string | null;
  sent_at: string | null;
  is_consolidated: boolean;
  created_at: string;
}

export interface NotificationDetailRecord extends NotificationRecord {
  delivery_events: DeliveryEventRecord[];
}

export interface SandboxInboxItemRecord {
  delivery_event_id: number;
  notification_id: number;
  party_id: number;
  party_name: string | null;
  channel: string;
  stage: string;
  language: string;
  recipient: string;
  subject: string | null;
  body: string;
  invoice_refs: string[];
  amount_npr: string | null;
  provider_name: string;
  provider_reference: string | null;
  event_status: string;
  occurred_at: string;
}

export interface QueueStatusRecord {
  company_id: number;
  send_mode: string;
  effective_send_mode: string;
  go_live_approved: boolean;
  queue_paused: boolean;
  ai_enabled_global: boolean;
  ai_drafts_enabled_company: boolean;
  counts_by_status: Record<string, number>;
  counts_by_delivery_status: Record<string, number>;
  rate_limits_per_minute: Record<string, number>;
}

export interface MessageTemplateRecord {
  id: number;
  company_id: number;
  channel: string;
  language: string;
  stage: string;
  version: number;
  subject: string | null;
  approved_content: string;
  is_approved: boolean;
  approved_by: number | null;
  approved_at: string | null;
  created_at: string;
}

export interface TemplatePreviewResult {
  template_id: number;
  template_version: number;
  subject: string | null;
  rendered_text: string;
  ai_enabled_effective: boolean;
  ai_used: boolean;
  fallback_used: boolean;
  validation: {
    is_valid: boolean;
    errors: string[];
    matched_rules: string[];
  };
}

export interface ProviderConfigRecord {
  channel: string;
  provider_name: string;
  is_active: boolean;
  key_version: number;
  has_secret: boolean;
  public_config: Record<string, unknown>;
  updated_at: string;
}

export interface EnqueueNotificationsResult {
  company_id: number;
  policy_version: number;
  evaluated_count: number;
  enqueued_queued_count: number;
  enqueued_approval_count: number;
  skipped_duplicate_count: number;
  consolidated_parties_count: number;
}

export interface ProcessQueueResult {
  company_id: number;
  queue_paused: boolean;
  recovered_stale_locks: number;
  claimed_count: number;
  sent_count: number;
  blocked_count: number;
  retried_count: number;
  dead_letter_count: number;
  rate_limited_count: number;
  skipped_duplicate_send_count: number;
}

export interface PriorReminderHistoryItem {
  notification_id: number;
  stage: string;
  channel: string;
  status: string;
  amount_npr: string | null;
  sent_at: string | null;
  created_at: string;
}

export interface ApprovalTaskRecord {
  id: number;
  company_id: number;
  notification_id: number;
  trigger_reason: string;
  assigned_to_user_id: number | null;
  assigned_to_name: string | null;
  decided_by_user_id: number | null;
  decided_by_name: string | null;
  decision: string;
  edited_content: string | null;
  comments: string | null;
  deferred_until: string | null;
  decided_at: string | null;
  expires_at: string | null;
  escalated: boolean;
  escalated_at: string | null;
  is_expired: boolean;
  created_at: string;
  party_id: number;
  party_name: string;
  party_code: string;
  invoice_refs: string[];
  amount_npr: string | null;
  due_date: string | null;
  channel: string;
  stage: string;
  language: string;
  subject_snapshot: string | null;
  proposed_content: string;
  notification_status: string;
  prior_history: PriorReminderHistoryItem[];
}

export interface DailySummaryRecord {
  id: number;
  company_id: number;
  summary_date: string;
  generated_at: string;
  metrics_json: Record<string, unknown>;
  narrative_text: string;
  ai_used: boolean;
  email_sent: boolean;
  email_recipient_count: number;
  provider_reference: string | null;
  is_read: boolean;
}

export interface PipelineStageResultRecord {
  stage: string;
  job_type: string;
  status: string;
  duration_ms: number;
  metrics: Record<string, unknown>;
  error: string | null;
}

export interface DailyPipelineRunRecord {
  company_id: number;
  as_of_utc: string;
  overall_status: string;
  stages: PipelineStageResultRecord[];
  summary_id: number | null;
}

export interface SystemJobRecord {
  id: number;
  company_id: number;
  job_type: string;
  schedule: string;
  run_status: string;
  retry_count: number;
  last_error: string | null;
  last_run_at: string | null;
  next_run_at: string | null;
  last_duration_ms: number | null;
  last_result_json: Record<string, unknown> | null;
}

export interface DetailedHealthComponentRecord {
  name: string;
  status: "ok" | "warning" | "unavailable";
  detail: string;
  meta: Record<string, unknown>;
}

export interface DetailedHealthRecord {
  overall_status: "ok" | "degraded" | "unhealthy";
  checked_at: string;
  data_mode: string;
  send_mode: string;
  stale_data_alert: boolean;
  components: DetailedHealthComponentRecord[];
  recent_jobs: SystemJobRecord[];
}

export interface OwnerDashboardKpisRecord {
  as_of_date: string;
  upcoming_days: number;
  total_outstanding_npr: string;
  open_invoices_count: number;
  due_today_npr: string;
  due_today_count: number;
  upcoming_due_npr: string;
  upcoming_due_count: number;
  overdue_npr: string;
  overdue_count: number;
  due_date_missing_npr: string;
  due_date_missing_count: number;
  total_payments_allocated_npr: string;
  total_unapplied_receipts_npr: string;
  total_advance_receipts_npr: string;
  open_exceptions_count: number;
  pending_approvals_count: number;
  failed_imports_count: number;
}

export interface AgingBucketStatRecord {
  bucket: string;
  label: string;
  count: number;
  amount_npr: string;
}

export interface TopDebtorPartyRecord {
  party_id: number;
  busy_party_code: string;
  display_name: string;
  open_invoice_count: number;
  outstanding_npr: string;
  overdue_npr: string;
  dnc_active: boolean;
}

export interface ReminderFunnelRecord {
  queued: number;
  approved: number;
  awaiting_approval: number;
  sending: number;
  sent: number;
  delivered: number;
  failed: number;
  dead_letter: number;
  blocked: number;
  cancelled: number;
}

export interface TrendPointRecord {
  trend_date: string;
  collections_npr: string;
  reminders_sent: number;
  reminders_delivered: number;
  outstanding_npr: string | null;
}

export interface ActivityTimelineItemRecord {
  id: number;
  timestamp: string;
  actor_role: string;
  action: string;
  entity_type: string;
  entity_id: string;
}

export interface SyncHealthOverviewRecord {
  is_data_stale: boolean;
  freshness_reason: string;
  last_successful_import_at: string | null;
  next_scheduled_sync_at: string | null;
  last_agent_heartbeat_at: string | null;
}

export interface OwnerDashboardRecord {
  kpis: OwnerDashboardKpisRecord;
  sync_health: SyncHealthOverviewRecord;
  aging_buckets: AgingBucketStatRecord[];
  top_debtors: TopDebtorPartyRecord[];
  reminder_funnel: ReminderFunnelRecord;
  daily_trends: TrendPointRecord[];
  activity_timeline: ActivityTimelineItemRecord[];
}

export interface PagedInvoicesRecord {
  items: InvoiceRecord[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  summary: {
    total_outstanding_npr: string;
    open_count: number;
    disputed_count: number;
  };
}

export interface PagedPartiesRecord {
  items: PartySummaryRecord[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export type ReportTypeKey =
  | "outstanding"
  | "due_overdue"
  | "reminder_activity"
  | "delivery_failure"
  | "reconciliation"
  | "import_sync_health"
  | "approval_exception"
  | "audit";

export type ReportExportFormat = "csv" | "xlsx" | "pdf";

export interface ReportColumnRecord {
  key: string;
  label: string;
  align: "left" | "right";
}

export interface ReportDataRecord {
  report_type: ReportTypeKey;
  title: string;
  subtitle: string;
  as_of_date: string;
  generated_at: string;
  columns: ReportColumnRecord[];
  rows: Array<Record<string, unknown>>;
  totals: Record<string, unknown>;
}

export interface GlobalDncItemRecord {
  id: number;
  party_id: number;
  busy_party_code: string;
  party_name: string;
  contact_id: number | null;
  channel: string;
  reason: string;
  review_date: string | null;
  active: boolean;
  created_at: string;
  re_enabled_at: string | null;
}

export interface GlobalContactOptOutItemRecord {
  contact_id: number;
  party_id: number;
  busy_party_code: string;
  party_name: string;
  contact_name: string | null;
  phone_e164: string | null;
  email: string | null;
  consent_status: string;
  opted_out: boolean;
}

export interface GlobalDncOverviewRecord {
  dnc_holds: GlobalDncItemRecord[];
  opted_out_contacts: GlobalContactOptOutItemRecord[];
}

export interface CompanyRecord {
  id: number;
  name: string;
  slug: string;
  timezone: string;
  currency: string;
  weekly_off_day: string;
  status: string;
}

export interface SystemSettingRecord {
  company_id: number;
  data_mode: DataMode;
  send_mode: SendMode;
  go_live_approved: boolean;
  go_live_checklist_json: Record<string, unknown>;
  go_live_approved_by: number | null;
  go_live_approved_at: string | null;
  pilot_allowlist_json: string[];
}

export interface BackupFileRecord {
  filename: string;
  size_bytes: number;
  modified_at: string;
}

export interface GoLiveChecklistItemRecord {
  key: string;
  section?: string;
  label: string;
  passed: boolean;
  detail: string;
  required: boolean;
  manual_attestation_key?: string | null;
}

export interface SystemJobRecord {
  id: number;
  job_type: string;
  run_status: string;
  last_run_at: string | null;
  next_run_at: string | null;
  last_duration_ms: number | null;
  last_error: string | null;
}

export interface AdminOverviewRecord {
  company: CompanyRecord;
  settings: SystemSettingRecord;
  masked_providers: ProviderConfigRecord[];
  sync_agent_key_id: string | null;
  sync_agent_secret_masked: string | null;
  ai_provider_configured: boolean;
  backup_dir: string;
  backups: BackupFileRecord[];
  recent_jobs: SystemJobRecord[];
  checklist: GoLiveChecklistItemRecord[];
}

export interface DiagnosticBlockerRecord {
  code: string;
  severity: string;
  title_en: string;
  title_ne: string;
  detail_en: string;
  detail_ne: string;
}

export interface MessagingDiagnosisRecord {
  company_id: number;
  env_send_mode: SendMode;
  company_send_mode: SendMode;
  effective_send_mode: SendMode;
  go_live_approved: boolean;
  queue_paused: boolean;
  is_data_stale: boolean;
  is_quiet_hours_now: boolean;
  timezone: string;
  local_time_str: string;
  configured_channels: string[];
  counts_by_status: Record<string, number>;
  blockers: DiagnosticBlockerRecord[];
  can_send_sandbox: boolean;
  can_send_live: boolean;
}

export interface TestSendResultRecord {
  channel: string;
  recipient: string;
  mode_used: SendMode;
  provider_name: string;
  delivery_status: string;
  provider_reference: string | null;
  error_code: string | null;
  error_message: string | null;
  sent_at: string;
}

export interface ChatbotCardRow {
  title: string;
  subtitle?: string | null;
  amount_npr?: string | null;
  badge?: string | null;
  badge_tone: "neutral" | "good" | "warn" | "danger";
  href?: string | null;
  party_id?: number | null;
  meta: Record<string, unknown>;
}

export interface ChatbotActionSuggestion {
  action_id: "resume_and_run_queue" | "queue_party_reminder" | "open_link";
  label: string;
  description: string;
  href?: string | null;
  party_id?: number | null;
  requires_permission?: string | null;
  allowed_for_user: boolean;
}

export interface ChatbotQueryResponse {
  intent: string;
  language: "en" | "ne";
  reply: string;
  facts_used: Record<string, unknown>;
  cards: ChatbotCardRow[];
  recommended_actions: ChatbotActionSuggestion[];
  quick_prompts: string[];
  active_party_id: number | null;
  grounded: boolean;
  generated_at: string;
}

export interface ChatbotActionResponse {
  action_id: string;
  ok: boolean;
  summary: string;
  details: Record<string, unknown>;
  executed_at: string;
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
