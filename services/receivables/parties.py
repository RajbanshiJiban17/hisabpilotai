"""Party registry, separated contacts, do-not-contact, and duplicate merge review."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from decimal import Decimal
from difflib import SequenceMatcher

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.imports.parsers import are_party_names_similar, normalize_party_name
from shared.db.models.enums import (
    ChannelType,
    ConsentStatus,
    ExceptionSeverity,
    ExceptionStatus,
    ExceptionType,
    LanguageCode,
    MergeReviewStatus,
    PartyStatus,
)
from shared.db.models.notifications import ExceptionRecord
from shared.db.models.receivables import (
    Adjustment,
    DoNotContact,
    Invoice,
    Party,
    PartyContact,
    PartyMergeReview,
    Payment,
)
from shared.schemas.common import normalize_nepal_phone
from shared.security.audit import AuditService

_LEGAL_STEM_RE = re.compile(
    r"\b(?:pvt|private|ltd|limited|co|company|inc|traders|enterprises)\b",
    re.IGNORECASE,
)


def compute_name_similarity(name_a: str, name_b: str) -> Decimal:
    """Return similarity score between 0.0000 and 1.0000 using stem + SequenceMatcher."""
    norm_a = normalize_party_name(name_a)
    norm_b = normalize_party_name(name_b)
    if not norm_a or not norm_b:
        return Decimal("0.0000")
    if norm_a == norm_b:
        return Decimal("1.0000")
    stem_a = " ".join(_LEGAL_STEM_RE.sub(" ", norm_a).split())
    stem_b = " ".join(_LEGAL_STEM_RE.sub(" ", norm_b).split())
    if stem_a and stem_a == stem_b:
        return Decimal("0.9500")
    ratio = SequenceMatcher(None, norm_a, norm_b).ratio()
    return Decimal(f"{ratio:.4f}")


def scan_similar_parties(db: Session, *, company_id: int) -> list[PartyMergeReview]:
    """Detect suspiciously similar non-merged parties and flag review items (never auto-merge)."""
    parties = (
        db.execute(
            select(Party)
            .where(Party.company_id == company_id, Party.merged_into_party_id.is_(None))
            .order_by(Party.id.asc())
        )
        .scalars()
        .all()
    )
    created_or_existing: list[PartyMergeReview] = []
    for i, primary in enumerate(parties):
        for candidate in parties[i + 1 :]:
            if not are_party_names_similar(primary.display_name, candidate.display_name):
                continue
            score = compute_name_similarity(primary.display_name, candidate.display_name)
            existing_pair = db.execute(
                select(PartyMergeReview).where(
                    PartyMergeReview.company_id == company_id,
                    PartyMergeReview.primary_party_id == primary.id,
                    PartyMergeReview.candidate_party_id == candidate.id,
                )
            ).scalar_one_or_none()
            if existing_pair is None:
                review = PartyMergeReview(
                    company_id=company_id,
                    primary_party_id=primary.id,
                    candidate_party_id=candidate.id,
                    similarity_score=score,
                    status=MergeReviewStatus.PENDING,
                )
                db.add(review)
                db.flush()
                created_or_existing.append(review)
            else:
                created_or_existing.append(existing_pair)
                review = existing_pair

            if review.status == MergeReviewStatus.PENDING:
                open_exc = (
                    db.execute(
                        select(ExceptionRecord).where(
                            ExceptionRecord.company_id == company_id,
                            ExceptionRecord.exception_type.in_(
                                [ExceptionType.AMBIGUOUS_PARTY, ExceptionType.DUPLICATE_PARTY]
                            ),
                            ExceptionRecord.linked_entity_type == "party",
                            ExceptionRecord.linked_entity_id.in_(
                                [str(candidate.id), str(primary.id)]
                            ),
                            ExceptionRecord.status.in_(
                                [ExceptionStatus.OPEN, ExceptionStatus.IN_PROGRESS]
                            ),
                        )
                    )
                    .scalars()
                    .first()
                )
                if open_exc is None:
                    db.add(
                        ExceptionRecord(
                            company_id=company_id,
                            exception_type=ExceptionType.AMBIGUOUS_PARTY,
                            linked_entity_type="party",
                            linked_entity_id=str(candidate.id),
                            severity=ExceptionSeverity.MEDIUM,
                            status=ExceptionStatus.OPEN,
                            details=(
                                f"Possible duplicate party '{candidate.display_name}' "
                                f"({candidate.busy_party_code}) vs '{primary.display_name}' "
                                f"({primary.busy_party_code}); similarity={score}. "
                                "Manual merge review required."
                            ),
                        )
                    )
    return created_or_existing


def review_party_merge(
    db: Session,
    *,
    company_id: int,
    review_id: int,
    action: str,
    resolution_reason: str,
    actor_user_id: int,
    actor_role: str,
) -> PartyMergeReview:
    """Resolve a flagged similar-party pair by authorized merge or dismissal."""
    review = db.execute(
        select(PartyMergeReview).where(
            PartyMergeReview.company_id == company_id, PartyMergeReview.id == review_id
        )
    ).scalar_one_or_none()
    if review is None:
        raise ValueError("Merge review record not found")
    if review.status != MergeReviewStatus.PENDING:
        raise ValueError(f"Merge review #{review_id} is already {review.status.value}")

    reason_clean = resolution_reason.strip()
    if not reason_clean:
        raise ValueError("Resolution reason is required")

    primary = db.execute(
        select(Party).where(Party.company_id == company_id, Party.id == review.primary_party_id)
    ).scalar_one()
    candidate = db.execute(
        select(Party).where(Party.company_id == company_id, Party.id == review.candidate_party_id)
    ).scalar_one()

    now = datetime.now(UTC)
    if action == "merge":
        if candidate.id == primary.id:
            raise ValueError("Cannot merge a party into itself")
        candidate.merged_into_party_id = primary.id
        candidate.status = PartyStatus.INACTIVE

        # Re-link invoices, payments, adjustments, and non-primary contacts to primary party
        for inv in (
            db.execute(
                select(Invoice).where(
                    Invoice.company_id == company_id, Invoice.party_id == candidate.id
                )
            )
            .scalars()
            .all()
        ):
            inv.party_id = primary.id

        for pay in (
            db.execute(
                select(Payment).where(
                    Payment.company_id == company_id, Payment.party_id == candidate.id
                )
            )
            .scalars()
            .all()
        ):
            pay.party_id = primary.id

        for adj in (
            db.execute(
                select(Adjustment).where(
                    Adjustment.company_id == company_id, Adjustment.party_id == candidate.id
                )
            )
            .scalars()
            .all()
        ):
            adj.party_id = primary.id

        for contact in (
            db.execute(
                select(PartyContact).where(
                    PartyContact.company_id == company_id, PartyContact.party_id == candidate.id
                )
            )
            .scalars()
            .all()
        ):
            contact.party_id = primary.id
            contact.is_primary = False

        review.status = MergeReviewStatus.MERGED
    elif action == "dismiss":
        review.status = MergeReviewStatus.DISMISSED
    else:
        raise ValueError("Action must be 'merge' or 'dismiss'")

    review.reviewed_by_user_id = actor_user_id
    review.resolution_reason = reason_clean
    review.reviewed_at = now

    related_exceptions = (
        db.execute(
            select(ExceptionRecord).where(
                ExceptionRecord.company_id == company_id,
                ExceptionRecord.exception_type.in_(
                    [ExceptionType.AMBIGUOUS_PARTY, ExceptionType.DUPLICATE_PARTY]
                ),
                ExceptionRecord.linked_entity_type == "party",
                ExceptionRecord.linked_entity_id.in_([str(candidate.id), str(primary.id)]),
                ExceptionRecord.status.in_([ExceptionStatus.OPEN, ExceptionStatus.IN_PROGRESS]),
            )
        )
        .scalars()
        .all()
    )
    for exc in related_exceptions:
        exc.status = ExceptionStatus.RESOLVED if action == "merge" else ExceptionStatus.DISMISSED
        exc.resolution_reason = f"merge_review_{action}"
        exc.resolution_notes = reason_clean
        exc.resolved_by_user_id = actor_user_id
        exc.resolved_at = now

    AuditService.record_event(
        db,
        company_id=company_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action=f"party.merge_review_{action}",
        entity_type="party_merge_review",
        entity_id=review.id,
        after={
            "primary_party_id": primary.id,
            "candidate_party_id": candidate.id,
            "status": review.status.value,
            "resolution_reason": reason_clean,
        },
    )
    db.commit()
    db.refresh(review)
    return review


def upsert_party_contact(
    db: Session,
    *,
    company_id: int,
    party_id: int,
    contact_name: str | None,
    phone: str | None,
    email: str | None,
    preferred_channel: ChannelType,
    preferred_language: LanguageCode,
    consent_status: ConsentStatus,
    opted_out: bool,
    is_primary: bool,
    actor_user_id: int,
    actor_role: str,
) -> PartyContact:
    """Create a separated contact entry for a party with Nepal phone normalization."""
    party = db.execute(
        select(Party).where(Party.company_id == company_id, Party.id == party_id)
    ).scalar_one_or_none()
    if party is None:
        raise ValueError("Party not found")

    phone_e164, is_mobile, is_landline = (
        normalize_nepal_phone(phone) if phone and phone.strip() else (None, False, False)
    )
    email_clean = email.strip() if email and email.strip() else None
    email_valid = (
        email_clean
        if (email_clean and "@" in email_clean and "." in email_clean.split("@")[-1])
        else None
    )

    if is_primary:
        existing_primaries = (
            db.execute(
                select(PartyContact).where(
                    PartyContact.company_id == company_id,
                    PartyContact.party_id == party_id,
                    PartyContact.is_primary.is_(True),
                )
            )
            .scalars()
            .all()
        )
        for existing in existing_primaries:
            existing.is_primary = False

    contact = PartyContact(
        company_id=company_id,
        party_id=party_id,
        contact_name=contact_name.strip() if contact_name else None,
        phone_e164=phone_e164,
        is_mobile_valid=is_mobile,
        is_landline=is_landline,
        email=email_valid,
        preferred_channel=preferred_channel,
        preferred_language=preferred_language,
        consent_status=consent_status,
        opted_out=opted_out,
        is_primary=is_primary,
    )
    db.add(contact)
    db.flush()

    if opted_out or consent_status == ConsentStatus.REVOKED:
        db.add(
            DoNotContact(
                company_id=company_id,
                party_id=party_id,
                contact_id=contact.id,
                channel="all",
                reason="Contact opted out / consent revoked",
                active=True,
                created_by=actor_user_id,
            )
        )

    AuditService.record_event(
        db,
        company_id=company_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="party.contact_added",
        entity_type="party_contact",
        entity_id=contact.id,
        after={
            "party_id": party_id,
            "preferred_channel": preferred_channel.value,
            "is_mobile_valid": is_mobile,
            "opted_out": opted_out,
        },
    )
    db.commit()
    db.refresh(contact)
    return contact


def set_do_not_contact(
    db: Session,
    *,
    company_id: int,
    party_id: int,
    active: bool,
    channel: str,
    reason: str,
    review_date: date | None,
    actor_user_id: int,
    actor_role: str,
) -> DoNotContact:
    """Create or re-enable a Do-Not-Contact suppression entry for a party."""
    party = db.execute(
        select(Party).where(Party.company_id == company_id, Party.id == party_id)
    ).scalar_one_or_none()
    if party is None:
        raise ValueError("Party not found")

    if active:
        dnc = DoNotContact(
            company_id=company_id,
            party_id=party_id,
            channel=channel,
            reason=reason.strip(),
            review_date=review_date,
            active=True,
            created_by=actor_user_id,
        )
        db.add(dnc)
        db.flush()
    else:
        existing_dnc = (
            db.execute(
                select(DoNotContact).where(
                    DoNotContact.company_id == company_id,
                    DoNotContact.party_id == party_id,
                    DoNotContact.active.is_(True),
                )
            )
            .scalars()
            .all()
        )
        if not existing_dnc:
            raise ValueError("No active Do-Not-Contact suppression entry found")
        now = datetime.now(UTC)
        for row in existing_dnc:
            row.active = False
            row.re_enabled_by = actor_user_id
            row.re_enabled_at = now
        dnc = existing_dnc[0]

    AuditService.record_event(
        db,
        company_id=company_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="party.dnc_enabled" if active else "party.dnc_cleared",
        entity_type="party",
        entity_id=party_id,
        after={"active": active, "channel": channel, "reason": reason.strip()},
    )
    db.commit()
    db.refresh(dnc)
    return dnc


def update_contact_suppression(
    db: Session,
    *,
    company_id: int,
    party_id: int,
    contact_id: int,
    opted_out: bool,
    consent_status: ConsentStatus,
    reason: str,
    review_date: date | None,
    actor_user_id: int,
    actor_role: str,
) -> PartyContact:
    """Suppress (opt-out) or re-enable an existing contact with reason, review_date, & audit."""
    contact = db.execute(
        select(PartyContact).where(
            PartyContact.id == contact_id,
            PartyContact.party_id == party_id,
            PartyContact.company_id == company_id,
        )
    ).scalar_one_or_none()
    if contact is None:
        raise ValueError("Contact not found")

    clean_reason = reason.strip()
    if len(clean_reason) < 3:
        raise ValueError("Reason must be at least 3 characters")

    before = {
        "opted_out": contact.opted_out,
        "consent_status": contact.consent_status.value,
    }
    contact.opted_out = opted_out
    contact.consent_status = consent_status
    now = datetime.now(UTC)

    if opted_out or consent_status == ConsentStatus.REVOKED:
        existing_dnc = db.execute(
            select(DoNotContact).where(
                DoNotContact.company_id == company_id,
                DoNotContact.party_id == party_id,
                DoNotContact.contact_id == contact_id,
                DoNotContact.active.is_(True),
            )
        ).scalar_one_or_none()
        if existing_dnc is None:
            db.add(
                DoNotContact(
                    company_id=company_id,
                    party_id=party_id,
                    contact_id=contact_id,
                    channel="all",
                    reason=clean_reason,
                    review_date=review_date,
                    active=True,
                    created_by=actor_user_id,
                )
            )
        else:
            existing_dnc.reason = clean_reason
            existing_dnc.review_date = review_date
    elif not opted_out and consent_status == ConsentStatus.GRANTED:
        active_dncs = list(
            db.execute(
                select(DoNotContact).where(
                    DoNotContact.company_id == company_id,
                    DoNotContact.party_id == party_id,
                    DoNotContact.contact_id == contact_id,
                    DoNotContact.active.is_(True),
                )
            )
            .scalars()
            .all()
        )
        for dnc_row in active_dncs:
            dnc_row.active = False
            dnc_row.re_enabled_by = actor_user_id
            dnc_row.re_enabled_at = now

    AuditService.record_event(
        db,
        company_id=company_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action=(
            "party.contact_suppressed"
            if (opted_out or consent_status == ConsentStatus.REVOKED)
            else "party.contact_reenabled"
        ),
        entity_type="party_contact",
        entity_id=contact.id,
        before=before,
        after={
            "opted_out": contact.opted_out,
            "consent_status": contact.consent_status.value,
            "reason": clean_reason,
            "review_date": review_date.isoformat() if review_date else None,
        },
    )
    db.commit()
    db.refresh(contact)
    return contact
