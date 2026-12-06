"""Versioned notification policy manager (validation, diff, rollback, holidays)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from shared.db.models.core import Holiday
from shared.db.models.notifications import Policy
from shared.schemas.policy import PolicyDiffItem, PolicyRuleConfig
from shared.security.audit import AuditService


def get_active_policy(db: Session, *, company_id: int) -> Policy:
    """Return active company policy or bootstrap validated default v1."""
    policy = db.execute(
        select(Policy).where(Policy.company_id == company_id, Policy.is_active.is_(True))
    ).scalar_one_or_none()
    if policy is not None:
        return policy

    latest = db.execute(
        select(Policy)
        .where(Policy.company_id == company_id)
        .order_by(Policy.version.desc())
    ).scalar_one_or_none()
    if latest is not None:
        latest.is_active = True
        latest.activated_at = datetime.now(UTC)
        db.flush()
        return latest

    default_cfg = PolicyRuleConfig()
    policy = Policy(
        company_id=company_id,
        version=1,
        is_active=True,
        rule_config_json=default_cfg.to_storage_json(),
        activated_at=datetime.now(UTC),
    )
    db.add(policy)
    db.flush()
    return policy


def get_policy_by_version(db: Session, *, company_id: int, version: int) -> Policy:
    policy = db.execute(
        select(Policy).where(Policy.company_id == company_id, Policy.version == version)
    ).scalar_one_or_none()
    if policy is None:
        raise ValueError(f"Policy version v{version} not found")
    return policy


def list_policies(db: Session, *, company_id: int) -> list[Policy]:
    get_active_policy(db, company_id=company_id)
    return list(
        db.execute(
            select(Policy)
            .where(Policy.company_id == company_id)
            .order_by(Policy.version.desc())
        )
        .scalars()
        .all()
    )


def parse_policy_config(policy: Policy) -> PolicyRuleConfig:
    return PolicyRuleConfig.model_validate(policy.rule_config_json)


def create_policy_version(
    db: Session,
    *,
    company_id: int,
    rule_config: PolicyRuleConfig,
    activate: bool,
    actor_user_id: int,
    actor_role: str,
) -> Policy:
    """Create an audited new policy version and optionally activate it."""
    prev_active = db.execute(
        select(Policy).where(Policy.company_id == company_id, Policy.is_active.is_(True))
    ).scalar_one_or_none()

    max_ver = db.execute(
        select(func.coalesce(func.max(Policy.version), 0)).where(
            Policy.company_id == company_id
        )
    ).scalar_one()
    next_ver = int(max_ver) + 1
    now = datetime.now(UTC)

    before_payload: dict[str, Any] | None = None
    if prev_active is not None:
        before_payload = {
            "version": prev_active.version,
            "is_active": prev_active.is_active,
            "rule_config": prev_active.rule_config_json,
        }
        if activate:
            prev_active.is_active = False

    stored_json = rule_config.to_storage_json()
    new_policy = Policy(
        company_id=company_id,
        version=next_ver,
        is_active=activate,
        rule_config_json=stored_json,
        created_by=actor_user_id,
        activated_at=now if activate else None,
    )
    db.add(new_policy)
    db.flush()

    AuditService.record_event(
        db,
        company_id=company_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="policy.created",
        entity_type="policy",
        entity_id=new_policy.id,
        before=before_payload,
        after={
            "version": new_policy.version,
            "is_active": new_policy.is_active,
            "rule_config": stored_json,
        },
    )
    db.commit()
    db.refresh(new_policy)
    return new_policy


def activate_policy_version(
    db: Session,
    *,
    company_id: int,
    version: int,
    actor_user_id: int,
    actor_role: str,
) -> Policy:
    """Activate or roll back to a specific policy version with before/after audit."""
    target = get_policy_by_version(db, company_id=company_id, version=version)
    prev_active = db.execute(
        select(Policy).where(Policy.company_id == company_id, Policy.is_active.is_(True))
    ).scalar_one_or_none()

    before_payload = (
        {
            "version": prev_active.version,
            "is_active": True,
            "rule_config": prev_active.rule_config_json,
        }
        if prev_active
        else None
    )

    if prev_active is not None and prev_active.id != target.id:
        prev_active.is_active = False

    target.is_active = True
    target.activated_at = datetime.now(UTC)

    AuditService.record_event(
        db,
        company_id=company_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="policy.activated",
        entity_type="policy",
        entity_id=target.id,
        before=before_payload,
        after={
            "version": target.version,
            "is_active": True,
            "rule_config": target.rule_config_json,
        },
    )
    db.commit()
    db.refresh(target)
    return target


def diff_policy_configs(
    config_a: PolicyRuleConfig, config_b: PolicyRuleConfig
) -> list[PolicyDiffItem]:
    """Compute field-level diff between two PolicyRuleConfig instances."""
    a_dict = config_a.to_storage_json()
    b_dict = config_b.to_storage_json()
    changes: list[PolicyDiffItem] = []
    for key in sorted(set(a_dict.keys()) | set(b_dict.keys())):
        old_v = a_dict.get(key)
        new_v = b_dict.get(key)
        if old_v != new_v:
            changes.append(PolicyDiffItem(field=key, old_value=old_v, new_value=new_v))
    return changes


def diff_policy_versions(
    db: Session,
    *,
    company_id: int,
    from_version: int,
    to_version: int,
) -> list[PolicyDiffItem]:
    p_a = get_policy_by_version(db, company_id=company_id, version=from_version)
    p_b = get_policy_by_version(db, company_id=company_id, version=to_version)
    return diff_policy_configs(parse_policy_config(p_a), parse_policy_config(p_b))


def list_holidays(db: Session, *, company_id: int) -> list[Holiday]:
    return list(
        db.execute(
            select(Holiday)
            .where(Holiday.company_id == company_id)
            .order_by(Holiday.holiday_date.asc())
        )
        .scalars()
        .all()
    )


def create_holiday(
    db: Session,
    *,
    company_id: int,
    holiday_date: date,
    name: str,
    is_recurring: bool,
    actor_user_id: int,
    actor_role: str,
) -> Holiday:
    existing = db.execute(
        select(Holiday).where(
            Holiday.company_id == company_id, Holiday.holiday_date == holiday_date
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise ValueError(f"Holiday already exists for {holiday_date.isoformat()}")

    holiday = Holiday(
        company_id=company_id,
        holiday_date=holiday_date,
        name=name.strip(),
        is_recurring=is_recurring,
    )
    db.add(holiday)
    db.flush()

    AuditService.record_event(
        db,
        company_id=company_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="holiday.created",
        entity_type="holiday",
        entity_id=holiday.id,
        after={
            "holiday_date": holiday_date.isoformat(),
            "name": holiday.name,
            "is_recurring": is_recurring,
        },
    )
    db.commit()
    db.refresh(holiday)
    return holiday


def delete_holiday(
    db: Session,
    *,
    company_id: int,
    holiday_id: int,
    actor_user_id: int,
    actor_role: str,
) -> None:
    holiday = db.execute(
        select(Holiday).where(Holiday.company_id == company_id, Holiday.id == holiday_id)
    ).scalar_one_or_none()
    if holiday is None:
        raise ValueError("Holiday not found")

    before = {"holiday_date": holiday.holiday_date.isoformat(), "name": holiday.name}
    db.delete(holiday)
    AuditService.record_event(
        db,
        company_id=company_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="holiday.deleted",
        entity_type="holiday",
        entity_id=holiday_id,
        before=before,
    )
    db.commit()


def is_date_holiday(check_date: date, holidays: list[Holiday]) -> bool:
    for h in holidays:
        if h.holiday_date == check_date:
            return True
        if h.is_recurring and (h.holiday_date.month, h.holiday_date.day) == (
            check_date.month,
            check_date.day,
        ):
            return True
    return False
