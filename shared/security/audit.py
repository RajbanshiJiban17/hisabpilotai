"""Tamper-evident, append-only, hash-chained audit event service."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from shared.db.models.core import AuditChainHead, AuditEvent
from shared.security.logging import redact_dict, request_id_ctx

GENESIS_HASH = "0" * 64


def compute_audit_row_hash(
    *,
    company_id: int,
    seq: int,
    actor_user_id: int | None,
    actor_role: str,
    request_id: str,
    action: str,
    entity_type: str,
    entity_id: str,
    before_json: dict[str, Any] | None,
    after_json: dict[str, Any] | None,
    created_at_iso: str,
    prev_hash: str,
) -> str:
    payload = {
        "company_id": company_id,
        "seq": seq,
        "actor_user_id": actor_user_id,
        "actor_role": actor_role,
        "request_id": request_id,
        "action": action,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "before_json": before_json,
        "after_json": after_json,
        "created_at": created_at_iso,
        "prev_hash": prev_hash,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _format_created_at(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).isoformat()


@dataclass(frozen=True)
class ChainVerificationResult:
    valid: bool
    checked_count: int
    broken_seq: int | None = None
    reason: str | None = None


class AuditService:
    """Append-only hash-chained audit writer and integrity verifier."""

    @staticmethod
    def record_event(
        db: Session,
        *,
        company_id: int,
        actor_user_id: int | None,
        actor_role: str,
        action: str,
        entity_type: str,
        entity_id: str | int,
        before: dict[str, Any] | None = None,
        after: dict[str, Any] | None = None,
        request_id: str | None = None,
    ) -> AuditEvent:
        """Append a redacted, hash-chained audit event within the active DB transaction."""
        stmt = (
            select(AuditChainHead)
            .where(AuditChainHead.company_id == company_id)
            .with_for_update()
        )
        head = db.execute(stmt).scalar_one_or_none()

        if head is None:
            latest = db.execute(
                select(AuditEvent)
                .where(AuditEvent.company_id == company_id)
                .order_by(AuditEvent.seq.desc())
                .limit(1)
            ).scalar_one_or_none()
            head = AuditChainHead(
                company_id=company_id,
                last_seq=latest.seq if latest else 0,
                last_hash=latest.row_hash if latest else GENESIS_HASH,
            )
            db.add(head)
            db.flush()

        next_seq = head.last_seq + 1
        prev_hash = head.last_hash
        now = datetime.now(UTC).replace(microsecond=0)
        created_at_iso = _format_created_at(now)
        req_id = request_id or request_id_ctx.get()

        safe_before: dict[str, Any] | None = redact_dict(before) if before is not None else None
        safe_after: dict[str, Any] | None = redact_dict(after) if after is not None else None
        entity_id_str = str(entity_id)

        row_hash = compute_audit_row_hash(
            company_id=company_id,
            seq=next_seq,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            request_id=req_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id_str,
            before_json=safe_before,
            after_json=safe_after,
            created_at_iso=created_at_iso,
            prev_hash=prev_hash,
        )

        event = AuditEvent(
            company_id=company_id,
            seq=next_seq,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            request_id=req_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id_str,
            before_json=safe_before,
            after_json=safe_after,
            prev_hash=prev_hash,
            row_hash=row_hash,
            created_at=now,
        )
        db.add(event)

        head.last_seq = next_seq
        head.last_hash = row_hash
        db.flush()
        return event

    @staticmethod
    def verify_chain(db: Session, *, company_id: int) -> ChainVerificationResult:
        """Recompute and verify every audit event hash in sequence for a company."""
        events = (
            db.execute(
                select(AuditEvent)
                .where(AuditEvent.company_id == company_id)
                .order_by(AuditEvent.seq.asc())
            )
            .scalars()
            .all()
        )

        expected_prev = GENESIS_HASH
        expected_seq = 1

        for ev in events:
            if ev.seq != expected_seq:
                return ChainVerificationResult(
                    valid=False,
                    checked_count=expected_seq - 1,
                    broken_seq=ev.seq,
                    reason=f"Sequence gap or mismatch: expected {expected_seq}, got {ev.seq}",
                )
            if ev.prev_hash != expected_prev:
                return ChainVerificationResult(
                    valid=False,
                    checked_count=expected_seq - 1,
                    broken_seq=ev.seq,
                    reason="prev_hash does not match preceding row_hash",
                )
            recomputed = compute_audit_row_hash(
                company_id=ev.company_id,
                seq=ev.seq,
                actor_user_id=ev.actor_user_id,
                actor_role=ev.actor_role,
                request_id=ev.request_id,
                action=ev.action,
                entity_type=ev.entity_type,
                entity_id=ev.entity_id,
                before_json=ev.before_json,
                after_json=ev.after_json,
                created_at_iso=_format_created_at(ev.created_at),
                prev_hash=ev.prev_hash,
            )
            if ev.row_hash != recomputed:
                return ChainVerificationResult(
                    valid=False,
                    checked_count=expected_seq - 1,
                    broken_seq=ev.seq,
                    reason="row_hash mismatch (tampering detected)",
                )
            expected_prev = ev.row_hash
            expected_seq += 1

        return ChainVerificationResult(valid=True, checked_count=len(events))
