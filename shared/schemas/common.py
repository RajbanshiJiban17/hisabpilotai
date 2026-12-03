"""Shared Pydantic v2 schemas, Decimal-as-string money serialization, and Nepal phone helpers."""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, PlainSerializer

TWO_DP = Decimal("0.01")


def quantize_money(value: Decimal | str | int) -> Decimal:
    """Parse and quantize money strictly via Decimal (never float)."""
    if isinstance(value, float):
        raise TypeError("float is prohibited for money values; pass Decimal or str")
    return Decimal(value).quantize(TWO_DP, rounding=ROUND_HALF_UP)


MoneyString = Annotated[
    Decimal,
    PlainSerializer(lambda v: str(quantize_money(v)), return_type=str, when_used="json"),
]


class APIModel(BaseModel):
    model_config = ConfigDict(from_attributes=True, str_strip_whitespace=True)


_MOBILE_RE = re.compile(r"^(?:\+977|977|0)?(9[678]\d{8})$")
_LANDLINE_RE = re.compile(r"^(?:\+977|977|0)?(1\d{6,7}|[2-9]\d{6,7})$")


def normalize_nepal_phone(raw_phone: str) -> tuple[str | None, bool, bool]:
    """Normalize Nepal phone numbers to E.164 (+977...).

    Returns: (e164_or_none, is_mobile_valid, is_landline)
    """
    cleaned = re.sub(r"[\s\-()]", "", raw_phone.strip())
    if not cleaned:
        return None, False, False

    m_mobile = _MOBILE_RE.match(cleaned)
    if m_mobile:
        return f"+977{m_mobile.group(1)}", True, False

    m_landline = _LANDLINE_RE.match(cleaned)
    if m_landline:
        return f"+977{m_landline.group(1)}", False, True

    return None, False, False
