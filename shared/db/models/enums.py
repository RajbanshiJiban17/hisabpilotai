"""Domain enumerations shared across ORM models, schemas, and services."""

from __future__ import annotations

from enum import StrEnum


class UserRole(StrEnum):
    OWNER_ADMIN = "owner_admin"
    ACCOUNTS_MANAGER = "accounts_manager"
    ACCOUNTS_STAFF = "accounts_staff"
    SUPERVISOR_APPROVER = "supervisor_approver"
    READONLY_VIEWER = "readonly_viewer"


class DataMode(StrEnum):
    DEMO = "demo"
    SHADOW = "shadow"
    LIVE = "live"


class SendMode(StrEnum):
    DRY_RUN = "dry_run"
    SANDBOX = "sandbox"
    LIVE = "live"


class ChannelType(StrEnum):
    WHATSAPP = "whatsapp"
    SMS = "sms"
    EMAIL = "email"
    NONE = "none"


class LanguageCode(StrEnum):
    EN = "en"
    NE = "ne"


class PartyStatus(StrEnum):
    ACTIVE = "active"
    INACTIVE = "inactive"
    BLOCKED = "blocked"


class ConsentStatus(StrEnum):
    GRANTED = "granted"
    PENDING = "pending"
    REVOKED = "revoked"


class DatasetType(StrEnum):
    PARTY = "party"
    INVOICE = "invoice"
    RECEIPT = "receipt"
    ADJUSTMENT = "adjustment"
    CONTACT = "contact"


class ImportStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    COMPLETED_WITH_ISSUES = "completed_with_issues"
    FAILED = "failed"
    DUPLICATE_SKIPPED = "duplicate_skipped"


class IssueResolutionStatus(StrEnum):
    OPEN = "open"
    RESOLVED = "resolved"
    IGNORED = "ignored"


class InvoiceStatus(StrEnum):
    OPEN = "open"
    PARTIAL = "partial"
    PAID = "paid"
    DISPUTED = "disputed"
    CANCELLED = "cancelled"


class PaymentStatus(StrEnum):
    MATCHED = "matched"
    PARTIAL = "partial"
    UNMATCHED = "unmatched"
    AMBIGUOUS = "ambiguous"


class AllocationMethod(StrEnum):
    EXACT_REF = "exact_ref"
    PARTY_FIFO = "party_fifo"
    MANUAL = "manual"


class AllocationStatus(StrEnum):
    ACTIVE = "active"
    REVERSED = "reversed"
    PENDING_REVIEW = "pending_review"


class AdjustmentType(StrEnum):
    CREDIT_NOTE = "credit_note"
    DEBIT_NOTE = "debit_note"
    DISCOUNT = "discount"
    WRITEOFF = "writeoff"


class AdjustmentStatus(StrEnum):
    APPLIED = "applied"
    UNLINKED = "unlinked"


class ReminderStage(StrEnum):
    PRE_DUE = "pre_due"
    DUE_TODAY = "due_today"
    OVERDUE_1 = "overdue_1"
    OVERDUE_2 = "overdue_2"
    FINAL_NOTICE = "final_notice"


class PolicyDecisionType(StrEnum):
    ELIGIBLE = "eligible"
    BLOCKED = "blocked"
    SCHEDULED = "scheduled"
    APPROVAL_REQUIRED = "approval_required"


class NotificationStatus(StrEnum):
    QUEUED = "queued"
    AWAITING_APPROVAL = "awaiting_approval"
    APPROVED = "approved"
    SENDING = "sending"
    SENT = "sent"
    DELIVERED = "delivered"
    FAILED = "failed"
    BLOCKED = "blocked"
    DEAD_LETTER = "dead_letter"
    CANCELLED = "cancelled"


class DeliveryEventStatus(StrEnum):
    ACCEPTED = "accepted"
    SENT = "sent"
    DELIVERED = "delivered"
    FAILED = "failed"
    UNKNOWN = "unknown"


class ApprovalDecision(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    EDITED_APPROVED = "edited_approved"
    REJECTED = "rejected"
    DEFERRED = "deferred"


class ExceptionType(StrEnum):
    UNMATCHED_PAYMENT = "unmatched_payment"
    AMBIGUOUS_PARTY = "ambiguous_party"
    MISSING_CONTACT = "missing_contact"
    DUPLICATE_PARTY = "duplicate_party"
    DISPUTED_BALANCE = "disputed_balance"
    IMPORT_ERROR = "import_error"
    HIGH_VALUE_APPROVAL = "high_value_approval"
    CHANNEL_FAILURE = "channel_failure"
    STALE_DATA = "stale_data"


class ExceptionSeverity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ExceptionStatus(StrEnum):
    OPEN = "open"
    IN_PROGRESS = "in_progress"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"


class SystemJobStatus(StrEnum):
    IDLE = "idle"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class MergeReviewStatus(StrEnum):
    PENDING = "pending"
    MERGED = "merged"
    DISMISSED = "dismissed"


class ConfidenceLevel(StrEnum):
    EXACT = "exact"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    NONE = "none"
