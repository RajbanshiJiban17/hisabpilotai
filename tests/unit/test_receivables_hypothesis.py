"""Unit and Hypothesis property tests for Day 3 receivables and reconciliation invariants."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from services.receivables.invoices import compute_due_aging, compute_invoice_outstanding
from services.receivables.parties import compute_name_similarity

pytestmark = pytest.mark.unit

MONEY_VALUES = st.decimals(
    min_value=Decimal("0.00"),
    max_value=Decimal("9999999.99"),
    places=2,
    allow_nan=False,
    allow_infinity=False,
)


@given(
    bill=st.decimals(
        min_value=Decimal("0.01"),
        max_value=Decimal("5000000.00"),
        places=2,
        allow_nan=False,
        allow_infinity=False,
    ),
    allocs=st.lists(MONEY_VALUES, min_size=0, max_size=5),
    credits=st.lists(MONEY_VALUES, min_size=0, max_size=3),
    debits=st.lists(MONEY_VALUES, min_size=0, max_size=2),
)
@settings(max_examples=120)
def test_invoice_outstanding_never_silently_negative(
    bill: Decimal,
    allocs: list[Decimal],
    credits: list[Decimal],
    debits: list[Decimal],
) -> None:
    alloc_sum = sum(allocs, start=Decimal("0.00"))
    credit_sum = sum(credits, start=Decimal("0.00"))
    debit_sum = sum(debits, start=Decimal("0.00"))

    bd = compute_invoice_outstanding(
        invoice_amount=bill,
        allocated_amount=alloc_sum,
        credit_adjustments=credit_sum,
        debit_adjustments=debit_sum,
    )

    assert bd.outstanding_amount >= Decimal("0.00")
    if bd.raw_outstanding < Decimal("0.00"):
        assert bd.has_negative_anomaly is True
        assert bd.outstanding_amount == Decimal("0.00")
        assert bd.overpayment_amount == -bd.raw_outstanding
    else:
        assert bd.has_negative_anomaly is False
        assert bd.outstanding_amount == bill - alloc_sum - credit_sum + debit_sum
        assert bd.overpayment_amount == Decimal("0.00")


@given(
    invoices=st.lists(
        st.decimals(
            min_value=Decimal("10.00"),
            max_value=Decimal("200000.00"),
            places=2,
            allow_nan=False,
            allow_infinity=False,
        ),
        min_size=1,
        max_size=10,
    ),
    receipts=st.lists(
        st.decimals(
            min_value=Decimal("1.00"),
            max_value=Decimal("250000.00"),
            places=2,
            allow_nan=False,
            allow_infinity=False,
        ),
        min_size=1,
        max_size=10,
    ),
)
@settings(max_examples=80)
def test_allocation_sum_never_exceeds_payment_or_invoice(
    invoices: list[Decimal],
    receipts: list[Decimal],
) -> None:
    """Model sequential exact allocation invariants over arbitrary Decimal bill/receipt streams."""
    inv_remaining = list(invoices)
    pay_unallocated = list(receipts)
    pay_alloc_totals = [Decimal("0.00") for _ in receipts]

    for p_idx, p_amt in enumerate(receipts):
        target_idx = p_idx % len(invoices)
        alloc = min(pay_unallocated[p_idx], inv_remaining[target_idx])
        pay_unallocated[p_idx] -= alloc
        pay_alloc_totals[p_idx] += alloc
        inv_remaining[target_idx] -= alloc

        assert pay_alloc_totals[p_idx] <= p_amt
        assert pay_unallocated[p_idx] >= Decimal("0.00")
        assert pay_alloc_totals[p_idx] + pay_unallocated[p_idx] == p_amt
        assert inv_remaining[target_idx] >= Decimal("0.00")


def test_due_aging_buckets_and_missing_due_date() -> None:
    as_of = date(2026, 11, 20)
    assert compute_due_aging(due_date=None, due_date_missing=True, as_of_date=as_of) == (
        0,
        "due_date_missing",
    )
    assert compute_due_aging(
        due_date=as_of + timedelta(days=5), due_date_missing=False, as_of_date=as_of
    ) == (0, "upcoming")
    assert compute_due_aging(due_date=as_of, due_date_missing=False, as_of_date=as_of) == (
        0,
        "due_today",
    )
    assert compute_due_aging(
        due_date=as_of - timedelta(days=7), due_date_missing=False, as_of_date=as_of
    ) == (7, "1-7")
    assert compute_due_aging(
        due_date=as_of - timedelta(days=15), due_date_missing=False, as_of_date=as_of
    ) == (15, "8-15")
    assert compute_due_aging(
        due_date=as_of - timedelta(days=30), due_date_missing=False, as_of_date=as_of
    ) == (30, "16-30")
    assert compute_due_aging(
        due_date=as_of - timedelta(days=60), due_date_missing=False, as_of_date=as_of
    ) == (60, "31-60")
    assert compute_due_aging(
        due_date=as_of - timedelta(days=61), due_date_missing=False, as_of_date=as_of
    ) == (61, "60+")


def test_similar_party_name_similarity_scores() -> None:
    score_stem = compute_name_similarity(
        "Sagarmatha Wholesale Trading Pvt. Ltd.",
        "Sagarmatha Wholesale Trading Co.",
    )
    assert score_stem >= Decimal("0.8600")
    score_diff = compute_name_similarity("Everest Traders", "Pokhara Hardware")
    assert score_diff < Decimal("0.6000")
