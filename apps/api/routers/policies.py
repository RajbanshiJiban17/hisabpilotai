"""Policy management, version diff/rollback, holiday calendar, due snapshot, and simulator."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.deps import require_csrf, require_permission
from services.policy.due_engine import build_company_due_snapshot
from services.policy.evaluator import (
    evaluate_and_record_company_policies,
    simulate_company_policies,
)
from services.policy.manager import (
    activate_policy_version,
    create_holiday,
    create_policy_version,
    delete_holiday,
    diff_policy_versions,
    get_active_policy,
    list_holidays,
    list_policies,
    parse_policy_config,
)
from shared.db.models.core import User
from shared.db.models.notifications import PolicyDecision
from shared.db.session import get_db
from shared.schemas.policy import (
    HolidayCreateRequest,
    HolidayOut,
    PolicyCreateRequest,
    PolicyDecisionOut,
    PolicyDiffOut,
    PolicyEvaluateNowResponse,
    PolicyOut,
    PolicySimulationDecisionOut,
    PolicySimulationRequest,
    PolicySimulationResponse,
    PolicyStepTraceOut,
)
from shared.security.rbac import Permission

router = APIRouter(prefix="/api/v1/policies", tags=["policies"])


@router.get("", response_model=list[PolicyOut])
def list_policy_versions(
    current_user: Annotated[User, Depends(require_permission(Permission.POLICIES_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> list[PolicyOut]:
    rows = list_policies(db, company_id=current_user.company_id)
    db.commit()
    return [PolicyOut.model_validate(r) for r in rows]


@router.get("/active", response_model=PolicyOut)
def get_active_policy_endpoint(
    current_user: Annotated[User, Depends(require_permission(Permission.POLICIES_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> PolicyOut:
    policy = get_active_policy(db, company_id=current_user.company_id)
    db.commit()
    return PolicyOut.model_validate(policy)


@router.post(
    "",
    response_model=PolicyOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf)],
)
def create_new_policy_version(
    payload: PolicyCreateRequest,
    current_user: Annotated[User, Depends(require_permission(Permission.POLICIES_MANAGE))],
    db: Annotated[Session, Depends(get_db)],
) -> PolicyOut:
    policy = create_policy_version(
        db,
        company_id=current_user.company_id,
        rule_config=payload.rule_config,
        activate=payload.activate,
        actor_user_id=current_user.id,
        actor_role=current_user.role.value,
    )
    return PolicyOut.model_validate(policy)


@router.post(
    "/{version}/activate",
    response_model=PolicyOut,
    dependencies=[Depends(require_csrf)],
)
def activate_or_rollback_policy_version(
    version: int,
    current_user: Annotated[User, Depends(require_permission(Permission.POLICIES_MANAGE))],
    db: Annotated[Session, Depends(get_db)],
) -> PolicyOut:
    try:
        policy = activate_policy_version(
            db,
            company_id=current_user.company_id,
            version=version,
            actor_user_id=current_user.id,
            actor_role=current_user.role.value,
        )
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(err)) from err
    return PolicyOut.model_validate(policy)


@router.get("/diff", response_model=PolicyDiffOut)
def diff_policies_endpoint(
    from_version: int,
    to_version: int,
    current_user: Annotated[User, Depends(require_permission(Permission.POLICIES_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> PolicyDiffOut:
    try:
        changes = diff_policy_versions(
            db,
            company_id=current_user.company_id,
            from_version=from_version,
            to_version=to_version,
        )
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(err)) from err
    return PolicyDiffOut(from_version=from_version, to_version=to_version, changes=changes)


@router.get("/due-snapshot")
def get_due_snapshot_endpoint(
    current_user: Annotated[User, Depends(require_permission(Permission.POLICIES_READ))],
    db: Annotated[Session, Depends(get_db)],
    as_of_datetime: datetime | None = None,
) -> dict[str, Any]:
    policy = get_active_policy(db, company_id=current_user.company_id)
    cfg = parse_policy_config(policy)
    snap = build_company_due_snapshot(
        db,
        company_id=current_user.company_id,
        as_of_utc=as_of_datetime,
        bucket_labels=cfg.ageing_buckets,
        pre_due_days=cfg.pre_due_days,
        overdue_2_min_days=cfg.overdue_2_min_days,
        final_notice_min_days=cfg.final_notice_min_days,
    )
    return {
        "company_id": snap.company_id,
        "timezone": snap.timezone,
        "calculation_timestamp": snap.calculation_timestamp.isoformat(),
        "as_of_date": snap.as_of_date.isoformat(),
        "total_open_invoices": len(snap.items),
        "bucket_counts": snap.bucket_counts,
        "bucket_totals": {k: f"{v:.2f}" for k, v in snap.bucket_totals.items()},
    }


@router.post(
    "/simulate",
    response_model=PolicySimulationResponse,
    dependencies=[Depends(require_csrf)],
)
def simulate_policy_endpoint(
    payload: PolicySimulationRequest,
    current_user: Annotated[User, Depends(require_permission(Permission.POLICIES_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> PolicySimulationResponse:
    try:
        tz_name, eval_dt_local, pol_ver, evaluated = simulate_company_policies(
            db,
            company_id=current_user.company_id,
            as_of_datetime=payload.as_of_datetime,
            party_id=payload.party_id,
            policy_version=payload.policy_version,
            draft_rule_config=payload.draft_rule_config,
            limit=payload.limit,
        )
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(err)) from err

    counts: dict[str, int] = {
        "eligible": 0,
        "approval_required": 0,
        "scheduled": 0,
        "blocked": 0,
    }
    items_out: list[PolicySimulationDecisionOut] = []
    for item in evaluated:
        counts[item.result.decision.value] = counts.get(item.result.decision.value, 0) + 1
        items_out.append(
            PolicySimulationDecisionOut(
                party_id=item.ctx.party_id,
                party_code=item.ctx.party_code,
                party_name=item.ctx.party_name,
                invoice_id=item.ctx.invoice_id,
                invoice_number=item.ctx.invoice_refs[0] if item.ctx.invoice_refs else None,
                invoice_refs=list(item.ctx.invoice_refs),
                outstanding_amount=item.ctx.outstanding_amount,
                days_until_due=item.ctx.days_until_due,
                days_overdue=item.ctx.days_overdue,
                aging_bucket=item.ctx.aging_bucket,
                stage=item.result.stage,
                decision=item.result.decision,
                reasons=item.result.reasons,
                selected_channel=item.result.selected_channel,
                language=item.result.language,
                scheduled_for=item.result.scheduled_for,
                idempotency_key=item.result.idempotency_key,
                step_trace=[
                    PolicyStepTraceOut(
                        step_no=s.step_no,
                        check_name=s.check_name,
                        passed=s.passed,
                        outcome=s.outcome,
                        detail=s.detail,
                    )
                    for s in item.result.step_trace
                ],
            )
        )

    return PolicySimulationResponse(
        as_of_local=eval_dt_local.isoformat(),
        timezone=tz_name,
        policy_version=pol_ver,
        calculation_timestamp=datetime.now(UTC),
        dry_run=True,
        summary_counts=counts,
        decisions=items_out,
    )


@router.post(
    "/evaluate-now",
    response_model=PolicyEvaluateNowResponse,
    dependencies=[Depends(require_csrf)],
)
def evaluate_now_endpoint(
    current_user: Annotated[User, Depends(require_permission(Permission.POLICIES_MANAGE))],
    db: Annotated[Session, Depends(get_db)],
    as_of_datetime: datetime | None = None,
) -> PolicyEvaluateNowResponse:
    now_utc = as_of_datetime or datetime.now(UTC)
    counts = evaluate_and_record_company_policies(
        db,
        company_id=current_user.company_id,
        as_of_utc=now_utc,
        actor_user_id=current_user.id,
        actor_role=current_user.role.value,
    )
    return PolicyEvaluateNowResponse(
        company_id=current_user.company_id,
        policy_version=counts["policy_version"],
        evaluated_count=counts["evaluated_count"],
        eligible_count=counts["eligible_count"],
        approval_required_count=counts["approval_required_count"],
        scheduled_count=counts["scheduled_count"],
        blocked_count=counts["blocked_count"],
        evaluated_at=now_utc,
    )


@router.get("/decisions", response_model=list[PolicyDecisionOut])
def list_policy_decisions_endpoint(
    current_user: Annotated[User, Depends(require_permission(Permission.POLICIES_READ))],
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[PolicyDecisionOut]:
    rows = (
        db.execute(
            select(PolicyDecision)
            .where(PolicyDecision.company_id == current_user.company_id)
            .order_by(PolicyDecision.id.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
    return [PolicyDecisionOut.model_validate(r) for r in rows]


@router.get("/holidays", response_model=list[HolidayOut])
def list_holidays_endpoint(
    current_user: Annotated[User, Depends(require_permission(Permission.SETTINGS_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> list[HolidayOut]:
    holidays = list_holidays(db, company_id=current_user.company_id)
    return [HolidayOut.model_validate(h) for h in holidays]


@router.post(
    "/holidays",
    response_model=HolidayOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf)],
)
def create_holiday_endpoint(
    payload: HolidayCreateRequest,
    current_user: Annotated[User, Depends(require_permission(Permission.POLICIES_MANAGE))],
    db: Annotated[Session, Depends(get_db)],
) -> HolidayOut:
    try:
        holiday = create_holiday(
            db,
            company_id=current_user.company_id,
            holiday_date=payload.holiday_date,
            name=payload.name,
            is_recurring=payload.is_recurring,
            actor_user_id=current_user.id,
            actor_role=current_user.role.value,
        )
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(err)) from err
    return HolidayOut.model_validate(holiday)


@router.delete(
    "/holidays/{holiday_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf)],
)
def delete_holiday_endpoint(
    holiday_id: int,
    current_user: Annotated[User, Depends(require_permission(Permission.POLICIES_MANAGE))],
    db: Annotated[Session, Depends(get_db)],
) -> None:
    try:
        delete_holiday(
            db,
            company_id=current_user.company_id,
            holiday_id=holiday_id,
            actor_user_id=current_user.id,
            actor_role=current_user.role.value,
        )
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(err)) from err
