"""End-to-end daily pipeline orchestrating all 11 stages with SystemJob tracking."""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.approvals.service import escalate_overdue_approvals
from services.imports.freshness import refresh_company_freshness
from services.imports.processor import process_import_job
from services.messaging.orchestrator import (
    enqueue_notifications_from_policy,
    process_company_queue,
    recover_stale_sending_locks,
)
from services.policy.due_engine import build_company_due_snapshot
from services.policy.evaluator import evaluate_and_record_company_policies
from services.receivables.parties import scan_similar_parties
from services.receivables.reconciliation import reconcile_company_payments
from services.reporting.daily_summary import generate_and_deliver_daily_summary
from services.reporting.reconciliation_report import build_reconciliation_report
from shared.db.models.core import SystemJob, SystemSetting
from shared.db.models.enums import (
    ApprovalDecision,
    ImportStatus,
    NotificationStatus,
    SystemJobStatus,
)
from shared.db.models.notifications import ApprovalTask, Notification
from shared.db.models.receivables import ImportJob, ImportRowIssue
from shared.schemas.day6 import DailyPipelineRunResponse, PipelineStageResultOut
from shared.security.audit import AuditService

PIPELINE_STAGES: tuple[str, ...] = (
    "import",
    "validate",
    "reconcile",
    "calculate",
    "policy",
    "prepare",
    "approval",
    "queue",
    "send",
    "track",
    "report",
)


def _upsert_system_job(
    db: Session,
    *,
    company_id: int,
    job_type: str,
    status: SystemJobStatus,
    started_at: datetime,
    duration_ms: int | None = None,
    result_json: dict[str, Any] | None = None,
    error_msg: str | None = None,
) -> SystemJob:
    row = db.execute(
        select(SystemJob).where(
            SystemJob.company_id == company_id,
            SystemJob.job_type == job_type,
        )
    ).scalar_one_or_none()
    if row is None:
        row = SystemJob(
            company_id=company_id,
            job_type=job_type,
            schedule="30 2 * * *",
            run_status=status,
            last_run_at=started_at,
            last_duration_ms=duration_ms,
            last_result_json=result_json,
            last_error=error_msg,
        )
        db.add(row)
    else:
        row.run_status = status
        row.last_run_at = started_at
        row.last_duration_ms = duration_ms
        row.last_result_json = result_json
        row.last_error = error_msg
        if status == SystemJobStatus.FAILED:
            row.retry_count += 1
    db.flush()
    return row


def _run_stage(
    db: Session,
    *,
    company_id: int,
    stage: str,
    now_utc: datetime,
    fn: Callable[[], dict[str, Any]],
) -> PipelineStageResultOut:
    job_type = f"pipeline.{stage}"
    _upsert_system_job(
        db,
        company_id=company_id,
        job_type=job_type,
        status=SystemJobStatus.RUNNING,
        started_at=now_utc,
    )
    t0 = time.monotonic()
    try:
        metrics = fn()
        dur_ms = round((time.monotonic() - t0) * 1000.0)
        _upsert_system_job(
            db,
            company_id=company_id,
            job_type=job_type,
            status=SystemJobStatus.SUCCEEDED,
            started_at=now_utc,
            duration_ms=dur_ms,
            result_json=metrics,
            error_msg=None,
        )
        db.commit()
        return PipelineStageResultOut(
            stage=stage,
            job_type=job_type,
            status=SystemJobStatus.SUCCEEDED,
            duration_ms=dur_ms,
            metrics=metrics,
        )
    except Exception as exc:
        dur_ms = round((time.monotonic() - t0) * 1000.0)
        err_txt = str(exc)[:500]
        _upsert_system_job(
            db,
            company_id=company_id,
            job_type=job_type,
            status=SystemJobStatus.FAILED,
            started_at=now_utc,
            duration_ms=dur_ms,
            result_json=None,
            error_msg=err_txt,
        )
        db.commit()
        return PipelineStageResultOut(
            stage=stage,
            job_type=job_type,
            status=SystemJobStatus.FAILED,
            duration_ms=dur_ms,
            error=err_txt,
        )


def run_end_to_end_daily_pipeline(
    db: Session,
    *,
    company_id: int,
    as_of_utc: datetime | None = None,
    use_ai: bool = True,
    send_summary_email: bool = True,
    actor_user_id: int | None = None,
    actor_role: str = "system",
) -> DailyPipelineRunResponse:
    """Execute the full 11-stage daily cycle:
    import->validate->reconcile->calculate->policy->prepare->approval->queue->send->track->report.
    """
    now = as_of_utc or datetime.now(UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)

    t_all0 = time.monotonic()
    _upsert_system_job(
        db,
        company_id=company_id,
        job_type="daily_pipeline",
        status=SystemJobStatus.RUNNING,
        started_at=now,
    )
    db.commit()

    stage_results: list[PipelineStageResultOut] = []
    summary_id: int | None = None

    def stage_import() -> dict[str, Any]:
        pending_jobs = list(
            db.execute(
                select(ImportJob)
                .where(
                    ImportJob.company_id == company_id,
                    ImportJob.status == ImportStatus.PENDING,
                )
                .order_by(ImportJob.id.asc())
            )
            .scalars()
            .all()
        )
        processed = 0
        for job in pending_jobs:
            process_import_job(
                db,
                company_id=company_id,
                job_id=job.id,
                actor_user_id=actor_user_id,
                actor_role=actor_role,
            )
            processed += 1
        return {"pending_imports_processed": processed}

    def stage_validate() -> dict[str, Any]:
        freshness = refresh_company_freshness(db, company_id=company_id, now_utc=now)
        issues_count = len(
            db.execute(select(ImportRowIssue.id).where(ImportRowIssue.company_id == company_id))
            .scalars()
            .all()
        )
        return {
            "is_data_stale": freshness.is_stale,
            "freshness_reason": freshness.reason,
            "total_import_issues": issues_count,
        }

    def stage_reconcile() -> dict[str, Any]:
        rec = reconcile_company_payments(
            db,
            company_id=company_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )
        merge_flags = scan_similar_parties(db, company_id=company_id)
        return {
            "exact_allocations": rec.exact_allocations_created,
            "matched_payments": rec.matched_count,
            "ambiguous_payments": rec.ambiguous_count,
            "similar_party_flags": len(merge_flags),
        }

    def stage_calculate() -> dict[str, Any]:
        snap = build_company_due_snapshot(db, company_id=company_id, as_of_utc=now)
        return {
            "as_of_date": snap.as_of_date.isoformat(),
            "total_open_invoices": len(snap.items),
            "bucket_counts": snap.bucket_counts,
        }

    def stage_policy() -> dict[str, Any]:
        return evaluate_and_record_company_policies(
            db,
            company_id=company_id,
            as_of_utc=now,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )

    def stage_prepare() -> dict[str, Any]:
        enq = enqueue_notifications_from_policy(
            db,
            company_id=company_id,
            as_of_utc=now,
            use_ai_drafts=use_ai,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )
        return {
            "queued": enq.enqueued_queued_count,
            "awaiting_approval": enq.enqueued_approval_count,
            "skipped_duplicate": enq.skipped_duplicate_count,
            "consolidated_parties": enq.consolidated_parties_count,
        }

    def stage_approval() -> dict[str, Any]:
        escalated = escalate_overdue_approvals(db, company_id=company_id, now_utc=now)
        pending = len(
            db.execute(
                select(ApprovalTask.id).where(
                    ApprovalTask.company_id == company_id,
                    ApprovalTask.decision == ApprovalDecision.PENDING,
                )
            )
            .scalars()
            .all()
        )
        return {"pending_approvals": pending, "escalated_overdue": escalated}

    def stage_queue() -> dict[str, Any]:
        recovered = recover_stale_sending_locks(db, company_id=company_id, now_utc=now)
        setting = db.execute(
            select(SystemSetting).where(SystemSetting.company_id == company_id)
        ).scalar_one_or_none()
        ready = len(
            db.execute(
                select(Notification.id).where(
                    Notification.company_id == company_id,
                    Notification.status.in_(
                        [NotificationStatus.QUEUED, NotificationStatus.APPROVED]
                    ),
                )
            )
            .scalars()
            .all()
        )
        return {
            "recovered_stale_locks": recovered,
            "queue_paused": bool(setting and setting.queue_paused),
            "ready_to_send": ready,
        }

    def stage_send() -> dict[str, Any]:
        res = process_company_queue(
            db,
            company_id=company_id,
            worker_id="daily-pipeline",
            batch_size=200,
            now_utc=now,
        )
        return {
            "queue_paused": res.queue_paused,
            "claimed": res.claimed_count,
            "sent": res.sent_count,
            "blocked": res.blocked_count,
            "retried": res.retried_count,
            "dead_letter": res.dead_letter_count,
        }

    def stage_track() -> dict[str, Any]:
        notifs = list(
            db.execute(select(Notification).where(Notification.company_id == company_id))
            .scalars()
            .all()
        )
        counts: dict[str, int] = {}
        for n in notifs:
            counts[n.status.value] = counts.get(n.status.value, 0) + 1
        return {"notification_status_totals": counts}

    def stage_report() -> dict[str, Any]:
        nonlocal summary_id
        rep = build_reconciliation_report(db, company_id=company_id, as_of_date=now.date())
        summary = generate_and_deliver_daily_summary(
            db,
            company_id=company_id,
            as_of_utc=now,
            send_email=send_summary_email,
            use_ai=use_ai,
        )
        summary_id = summary.id
        return {
            "summary_id": summary.id,
            "summary_date": summary.summary_date.isoformat(),
            "computed_net_outstanding": f"{rep.totals.computed_net_outstanding:.2f}",
            "reconciliation_balanced": rep.totals.reconciliation_balanced,
            "email_sent": summary.email_sent,
        }

    stage_fns: list[tuple[str, Callable[[], dict[str, Any]]]] = [
        ("import", stage_import),
        ("validate", stage_validate),
        ("reconcile", stage_reconcile),
        ("calculate", stage_calculate),
        ("policy", stage_policy),
        ("prepare", stage_prepare),
        ("approval", stage_approval),
        ("queue", stage_queue),
        ("send", stage_send),
        ("track", stage_track),
        ("report", stage_report),
    ]

    any_failed = False
    for name, fn in stage_fns:
        res = _run_stage(db, company_id=company_id, stage=name, now_utc=now, fn=fn)
        stage_results.append(res)
        if res.status == SystemJobStatus.FAILED:
            any_failed = True

    total_ms = round((time.monotonic() - t_all0) * 1000.0)
    overall_status = SystemJobStatus.FAILED if any_failed else SystemJobStatus.SUCCEEDED
    _upsert_system_job(
        db,
        company_id=company_id,
        job_type="daily_pipeline",
        status=overall_status,
        started_at=now,
        duration_ms=total_ms,
        result_json={
            "stages_total": len(stage_results),
            "stages_failed": sum(1 for s in stage_results if s.status == SystemJobStatus.FAILED),
            "summary_id": summary_id,
        },
        error_msg="One or more pipeline stages failed" if any_failed else None,
    )
    AuditService.record_event(
        db,
        company_id=company_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="pipeline.daily_completed",
        entity_type="company",
        entity_id=company_id,
        after={
            "overall_status": overall_status.value,
            "duration_ms": total_ms,
            "summary_id": summary_id,
        },
    )
    db.commit()

    return DailyPipelineRunResponse(
        company_id=company_id,
        as_of_utc=now,
        overall_status=overall_status,
        stages=stage_results,
        summary_id=summary_id,
    )
