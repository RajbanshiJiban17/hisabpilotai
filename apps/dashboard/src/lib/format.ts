/** Human-readable currency, date, and domain label formatters for HisabPilot AI UI. */

const nprFormatter = new Intl.NumberFormat("en-IN", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

export function formatNpr(
  value: string | number | null | undefined,
  withPrefix = true,
): string {
  if (value === null || value === undefined || value === "") return "—";
  const num = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(num)) return String(value);
  const formatted = nprFormatter.format(num);
  return withPrefix ? `NPR ${formatted}` : formatted;
}

export function formatShortDate(value: string | null | undefined): string {
  if (!value) return "Not set";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  return d.toLocaleDateString("en-GB", {
    day: "2-digit",
    month: "short",
    year: "numeric",
  });
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "Not yet";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  return d.toLocaleString("en-GB", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

const DECISION_LABELS: Record<string, string> = {
  eligible: "Ready to Send",
  approval_required: "Needs Approval",
  scheduled: "Scheduled Later",
  blocked: "Paused / Blocked",
};

export function formatDecision(decision: string): string {
  return DECISION_LABELS[decision] ?? decision;
}

const REASON_LABELS: Record<string, string> = {
  POLICY_ELIGIBLE: "Passed all checks; ready for automatic reminder",
  STALE_DATA: "Paused because latest BUSY sync is overdue",
  DUE_DATE_MISSING: "Missing due date on invoice (no guessing)",
  UNCONFIDENT_MATCH: "Pending duplicate-party or payment conflict",
  STAGE_NOT_ELIGIBLE: "No invoice is due or in active reminder stage",
  NON_POSITIVE_OUTSTANDING: "No positive balance remaining",
  BELOW_MIN_AMOUNT: "Balance is below minimum reminder threshold",
  SEGMENT_EXCLUDED: "Customer segment excluded by policy",
  SEGMENT_NOT_INCLUDED: "Customer segment outside allowed list",
  DO_NOT_CONTACT_ACTIVE: "Customer is on Do-Not-Contact hold",
  CONTACT_OPTED_OUT: "Customer opted out of reminders",
  CONSENT_NOT_GRANTED: "Messaging consent not granted",
  INVALID_OR_MISSING_CONTACT: "Missing or invalid Nepal mobile / email",
  INVOICE_DISPUTED: "Invoice is marked disputed",
  PARTY_BLOCKED: "Customer account is blocked",
  PARTY_INACTIVE: "Customer account is inactive",
  FREQUENCY_CAP_REACHED: "30-day reminder limit reached",
  COOLDOWN_ACTIVE: "Waiting for cooldown period to pass",
  WEEKLY_OFF_DAY: "Weekly off day (e.g. Saturday)",
  DISALLOWED_WEEKDAY: "Outside allowed reminder weekdays",
  PUBLIC_HOLIDAY: "Company / public holiday",
  QUIET_HOURS: "During configured quiet hours",
  OUTSIDE_SEND_WINDOW: "Outside allowed daytime send hours",
  HIGH_VALUE_THRESHOLD: "Amount meets or exceeds high-value approval limit",
  OVERDUE_AGE_THRESHOLD: "Overdue days exceed automatic send limit",
  SENSITIVE_ACCOUNT: "Marked as sensitive customer account",
  SEGMENT_APPROVAL_RULE: "Customer segment requires owner approval",
  ESCALATION_STAGE_APPROVAL: "Final notice stage requires approval",
  DUPLICATE_IDEMPOTENCY: "Already queued/sent today for this stage",
};

export function formatReason(code: string): string {
  return REASON_LABELS[code] ?? code.replaceAll("_", " ").toLowerCase();
}

const STEP_LABELS: Record<string, string> = {
  fresh_busy_sync: "1. BUSY Sync Freshness",
  confident_match: "2. Invoice & Party Confidence",
  positive_valid_amount: "3. Positive Balance & Threshold",
  contact_valid_permitted: "4. Contact & Consent Check",
  dispute_or_account_block: "5. Dispute & Account Status",
  allowed_time_and_frequency: "6. Schedule, Holidays & Cooldown",
  approval_rules: "7. Owner Approval Rules",
  duplicate_idempotency_check: "8. Duplicate Send Guard",
};

export function formatStepName(name: string): string {
  return STEP_LABELS[name] ?? name.replaceAll("_", " ");
}

const BUCKET_LABELS: Record<string, string> = {
  upcoming: "Not Yet Due",
  due_today: "Due Today",
  current: "Current",
  due_date_missing: "No Due Date",
  "1-7": "1–7 Days Overdue",
  "8-15": "8–15 Days Overdue",
  "16-30": "16–30 Days Overdue",
  "31-60": "31–60 Days Overdue",
  "60+": "60+ Days Overdue",
};

export function formatAgingBucket(bucket: string): string {
  return BUCKET_LABELS[bucket] ?? `${bucket} Days`;
}

const STAGE_LABELS: Record<string, string> = {
  pre_due: "Pre-Due",
  due_today: "Due Today",
  overdue_1: "Overdue 1",
  overdue_2: "Overdue 2",
  final_notice: "Final Notice",
};

export function formatStage(stage: string | null | undefined): string {
  if (!stage) return "Not in stage";
  return STAGE_LABELS[stage] ?? stage;
}

const EXCEPTION_TYPE_LABELS: Record<string, string> = {
  unmatched_payment: "Unmatched Payment",
  ambiguous_party: "Similar Party Name",
  missing_contact: "Missing / Invalid Contact",
  duplicate_party: "Duplicate Party",
  disputed_balance: "Disputed / Balance Issue",
  import_error: "Import File Error",
  high_value_approval: "High-Value Approval",
  channel_failure: "Delivery Failure",
  stale_data: "Stale Sync Data",
};

export function formatExceptionType(type: string): string {
  return EXCEPTION_TYPE_LABELS[type] ?? type.replaceAll("_", " ");
}

const STATUS_LABELS: Record<string, string> = {
  open: "Open",
  partial: "Partial",
  paid: "Paid",
  disputed: "Disputed",
  cancelled: "Cancelled",
  matched: "Matched",
  unmatched: "Unmatched",
  ambiguous: "Needs Review",
  in_progress: "In Progress",
  resolved: "Resolved",
  dismissed: "Dismissed",
  applied: "Applied",
  unlinked: "Needs Invoice Link",
  completed: "Completed",
  completed_with_issues: "Completed (with warnings)",
  failed: "Failed",
  active: "Active",
  inactive: "Inactive",
  blocked: "Blocked",
  queued: "Queued",
  awaiting_approval: "Needs Approval",
  approved: "Approved",
  sending: "Sending...",
  sent: "Sent",
  delivered: "Delivered",
  dead_letter: "Dead Letter",
  accepted: "Recorded (Dry-Run)",
  unknown: "Unknown (Unconfirmed)",
  pending: "Pending Review",
  edited_approved: "Edited & Approved",
  rejected: "Rejected",
  deferred: "Deferred",
  idle: "Idle",
  running: "Running",
  succeeded: "Succeeded",
};

export function formatStatus(status: string): string {
  return STATUS_LABELS[status] ?? status.replaceAll("_", " ");
}

const CHANNEL_LABELS: Record<string, string> = {
  whatsapp: "WhatsApp",
  sms: "SMS",
  email: "Email",
  none: "None",
};

export function formatChannel(channel: string | null | undefined): string {
  if (!channel) return "—";
  return CHANNEL_LABELS[channel] ?? channel;
}
