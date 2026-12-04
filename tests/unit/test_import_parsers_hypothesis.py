"""Property-based and unit tests for Day 2 parsers, security, freshness, and sync agent."""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import zipfile
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from hypothesis import given
from hypothesis import strategies as st

from services.imports.freshness import evaluate_freshness
from services.imports.parsers import (
    RowParseError,
    are_party_names_similar,
    normalize_party_name,
    parse_busy_date,
    parse_decimal_amount,
    validate_invoice_number,
)
from services.imports.security import ImportSecurityError, validate_and_store_upload
from tools.demo.generate import generate_demo_dataset

pytestmark = pytest.mark.unit


def _load_sync_agent_module() -> object:
    agent_path = Path("apps/sync-agent/agent.py")
    spec = importlib.util.spec_from_file_location("sync_agent_day2", agent_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@given(
    amount=st.decimals(
        min_value=Decimal("0.00"),
        max_value=Decimal("999999999.99"),
        places=2,
        allow_nan=False,
        allow_infinity=False,
    ),
    use_prefix=st.booleans(),
    use_commas=st.booleans(),
)
def test_property_decimal_money_parsing(
    amount: Decimal, use_prefix: bool, use_commas: bool
) -> None:
    text = f"{amount:,.2f}" if use_commas else f"{amount:.2f}"
    if use_prefix:
        text = f"NPR {text}"
    parsed = parse_decimal_amount(text, allow_zero=True, allow_negative=False)
    assert parsed == amount
    assert isinstance(parsed, Decimal)


@given(
    neg=st.decimals(
        min_value=Decimal("-999999.99"),
        max_value=Decimal("-0.01"),
        places=2,
        allow_nan=False,
        allow_infinity=False,
    )
)
def test_property_negative_amounts_rejected(neg: Decimal) -> None:
    with pytest.raises(RowParseError) as exc_info:
        parse_decimal_amount(str(neg), allow_negative=False)
    assert exc_info.value.issue_code == "NEGATIVE_AMOUNT"


@given(
    target_date=st.dates(min_value=date(2000, 1, 1), max_value=date(2099, 12, 31)),
    fmt=st.sampled_from(["%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d", "%d.%m.%Y"]),
)
def test_property_busy_date_parsing(target_date: date, fmt: str) -> None:
    formatted = target_date.strftime(fmt)
    assert parse_busy_date(formatted) == target_date


def test_money_rejects_float_and_text() -> None:
    with pytest.raises(TypeError):
        parse_decimal_amount(100.50)  # type: ignore[arg-type]
    with pytest.raises(RowParseError) as exc_info:
        parse_decimal_amount("N/A")
    assert exc_info.value.issue_code == "INVALID_AMOUNT"
    assert validate_invoice_number(" INV/2083/001 ") == "INV/2083/001"


def test_upload_security_magic_bytes_and_zip_bomb(tmp_path: Path) -> None:
    # Disguised Windows EXE with .csv extension
    with pytest.raises(ImportSecurityError) as exc1:
        validate_and_store_upload(
            company_id=1,
            filename="evil.csv",
            content=b"MZ\x90\x00binary",
            storage_dir=tmp_path,
        )
    assert exc1.value.code == "INVALID_MAGIC_BYTES"

    # Invalid UTF-8 encoding
    with pytest.raises(ImportSecurityError) as exc2:
        validate_and_store_upload(
            company_id=1,
            filename="bad.csv",
            content=b"Col1,Col2\nA,\xff\xfe",
            storage_dir=tmp_path,
        )
    assert exc2.value.code == "ENCODING_ERROR"

    # High-ratio zip-bomb style XLSX
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("xl/sheet1.xml", "A" * 500_000)
    with pytest.raises(ImportSecurityError) as exc3:
        validate_and_store_upload(
            company_id=1,
            filename="bomb.xlsx",
            content=buf.getvalue(),
            storage_dir=tmp_path,
        )
    assert exc3.value.code == "ZIP_BOMB"


def test_party_name_normalization_and_similarity() -> None:
    assert normalize_party_name("  Everest   Traders Pvt. Ltd. ") == "everest traders pvt ltd"
    assert are_party_names_similar(
        "Sagarmatha Wholesale Trading Pvt. Ltd.",
        "Sagarmatha Wholesale Trading Co.",
    )
    assert not are_party_names_similar("Everest Traders", "Pokhara Suppliers")


def test_freshness_evaluation_schedule() -> None:
    # Never imported -> stale
    s1 = evaluate_freshness(
        company_id=1,
        timezone_name="Asia/Kathmandu",
        expected_sync_time="02:00",
        stale_after_hours=26,
        last_successful_import_at=None,
        last_agent_heartbeat_at=None,
        now_utc=datetime(2026, 12, 4, 5, 0, tzinfo=UTC),
    )
    assert s1.is_stale is True
    assert s1.reason == "no_successful_import_yet"

    # Imported at 02:15 NPT (20:30 UTC prev day), checked at 08:00 NPT (02:15 UTC) -> fresh
    s2 = evaluate_freshness(
        company_id=1,
        timezone_name="Asia/Kathmandu",
        expected_sync_time="02:00",
        stale_after_hours=26,
        last_successful_import_at=datetime(2026, 12, 3, 20, 30, tzinfo=UTC),
        last_agent_heartbeat_at=datetime(2026, 12, 4, 2, 0, tzinfo=UTC),
        now_utc=datetime(2026, 12, 4, 2, 15, tzinfo=UTC),
    )
    assert s2.is_stale is False
    assert s2.reason == "fresh"

    # Missed today's 02:00 NPT sync, checked at 06:00 NPT (00:15 UTC) -> stale
    s3 = evaluate_freshness(
        company_id=1,
        timezone_name="Asia/Kathmandu",
        expected_sync_time="02:00",
        stale_after_hours=26,
        last_successful_import_at=datetime(2026, 12, 2, 20, 30, tzinfo=UTC),
        last_agent_heartbeat_at=None,
        now_utc=datetime(2026, 12, 4, 0, 15, tzinfo=UTC),
    )
    assert s3.is_stale is True


def test_demo_generator_300_parties_scale(tmp_path: Path) -> None:
    counts = generate_demo_dataset(num_parties=300, seed=42, out_dir=tmp_path)
    assert counts["parties"] == 300
    assert counts["invoices"] == 1502
    assert counts["receipts"] == 800
    assert (tmp_path / "day2" / "party_master.xlsx").exists()
    assert (tmp_path / "bad_files" / "wrong_encoding.csv").exists()


def test_sync_agent_missed_run_retry_and_restart_dedup(tmp_path: Path) -> None:
    mod = _load_sync_agent_module()
    watch = tmp_path / "incoming"
    archive = tmp_path / "archive"
    state_file = tmp_path / "state.json"
    watch.mkdir()
    (watch / "party_master.csv").write_text("Party Code,Party Name\nP1,Test\n", encoding="utf-8")
    (watch / "outstanding_invoices.csv").write_text(
        "Party Code,Voucher Key,Vch No.,Date,Bill Amount,Pending Amount\n"
        "P1,V1,INV-1,2026-11-01,100.00,100.00\n",
        encoding="utf-8",
    )

    cfg = mod.AgentConfig(  # type: ignore[attr-defined]
        api_base_url="http://api.local/api/v1",
        company_id=1,
        key_id="agent-01",
        hmac_secret="agent-secret",
        watch_dir=watch,
        archive_dir=archive,
        state_file=state_file,
        schedule_time="02:00",
        timezone="Asia/Kathmandu",
        max_retries=3,
        retry_base_seconds=0.01,
    )
    state = mod.AgentState.load(state_file)  # type: ignore[attr-defined]

    # Missed 02:00 Asia/Kathmandu -> woke up at 09:30 NPT (03:45 UTC)
    wake_utc = datetime(2026, 12, 4, 3, 45, tzinfo=UTC)
    assert mod.is_scheduled_run_due(  # type: ignore[attr-defined]
        now_utc=wake_utc,
        schedule_time="02:00",
        timezone_name="Asia/Kathmandu",
        state=state,
    )

    attempts = {"upload": 0}
    uploaded_order: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/agent/upload"):
            attempts["upload"] += 1
            if attempts["upload"] == 1:
                return httpx.Response(503, json={"detail": "transient"})
            body_text = request.content.decode("utf-8", errors="ignore")
            for fn in ("party_master.csv", "outstanding_invoices.csv"):
                if fn in body_text:
                    uploaded_order.append(fn)
            return httpx.Response(
                200, json={"job": {"id": attempts["upload"]}, "duplicate_detected": False}
            )
        if request.url.path.endswith("/agent/heartbeat"):
            return httpx.Response(
                200,
                content=json.dumps(
                    {
                        "ok": True,
                        "company_id": 1,
                        "server_time_utc": wake_utc.isoformat(),
                        "is_data_stale": False,
                    }
                ),
            )
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(handler)) as mock_client:
        uploaded = mod.scan_and_sync_once(  # type: ignore[attr-defined]
            config=cfg, state=state, client=mock_client, now_utc=wake_utc
        )
        assert uploaded == ["party_master.csv", "outstanding_invoices.csv"]
        assert uploaded_order == ["party_master.csv", "outstanding_invoices.csv"]

        # Simulate agent restart: load persisted state -> same day not due, files skipped
        restarted_state = mod.AgentState.load(state_file)  # type: ignore[attr-defined]
        assert not mod.is_scheduled_run_due(  # type: ignore[attr-defined]
            now_utc=wake_utc,
            schedule_time="02:00",
            timezone_name="Asia/Kathmandu",
            state=restarted_state,
        )
        second_run = mod.scan_and_sync_once(  # type: ignore[attr-defined]
            config=cfg, state=restarted_state, client=mock_client, now_utc=wake_utc
        )
        assert second_run == []
