"""Load & performance benchmark: 5,000 parties + 50,000 invoices (import, dashboard, queue)."""

from __future__ import annotations

import json
import os
import statistics
import sys
import time
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from dotenv import load_dotenv
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from apps.api.main import create_app
from apps.api.rate_limit import RateLimiter, get_rate_limiter
from services.messaging.orchestrator import enqueue_notifications_from_policy, process_company_queue
from services.policy.manager import get_active_policy
from services.reporting.owner_dashboard import build_owner_dashboard
from shared.config import get_settings
from shared.db.models.core import (
    AuditChainHead,
    AuditEvent,
    Company,
    Holiday,
    ProviderCredential,
    RefreshToken,
    SystemJob,
    SystemSetting,
    User,
)
from shared.db.models.enums import (
    ChannelType,
    ConsentStatus,
    DataMode,
    InvoiceStatus,
    LanguageCode,
    PartyStatus,
    SendMode,
    UserRole,
)
from shared.db.models.notifications import (
    ApprovalTask,
    DailySummary,
    DeliveryEvent,
    ExceptionComment,
    ExceptionRecord,
    MessageTemplate,
    Notification,
    Policy,
    PolicyDecision,
)
from shared.db.models.receivables import (
    Adjustment,
    ColumnMapping,
    DoNotContact,
    ImportJob,
    ImportRowIssue,
    Invoice,
    Party,
    PartyContact,
    PartyMergeReview,
    Payment,
    PaymentAllocation,
)
from shared.db.session import create_app_engine, get_db
from shared.security.passwords import hash_password

load_dotenv()


def _pct95(samples_ms: list[float]) -> float:
    ordered = sorted(samples_ms)
    idx = min(len(ordered) - 1, max(0, round(0.95 * len(ordered)) - 1))
    return round(ordered[idx], 2)


def run_50k_load_benchmark(
    *,
    num_parties: int = 5000,
    invoices_per_party: int = 10,
    queue_batch_size: int = 500,
) -> dict[str, object]:
    """Benchmark 5k parties / 50k invoices across DB, API, and notification queue."""
    settings = get_settings()
    db_url = os.environ.get("TEST_DATABASE_URL") or settings.database_url
    engine = create_app_engine(db_url)
    factory = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)

    slug = f"load50k-{uuid.uuid4().hex[:8]}"

    try:
        with factory() as db:
            company = Company(
                name=f"LoadTest 50K ({slug})", slug=slug, timezone="Asia/Kathmandu", currency="NPR"
            )
            db.add(company)
            db.flush()
            owner = User(
                company_id=company.id,
                email=f"owner@{slug}.example.com",
                full_name="Load Bench Owner",
                role=UserRole.OWNER_ADMIN,
                password_hash=hash_password("BenchOwner@2026!"),
                is_active=True,
            )
            db.add(owner)
            db.add(
                SystemSetting(
                    company_id=company.id,
                    data_mode=DataMode.DEMO,
                    send_mode=SendMode.DRY_RUN,
                    is_data_stale=False,
                    last_successful_import_at=datetime.now(UTC),
                )
            )
            get_active_policy(db, company_id=company.id)
            db.commit()

            # 1. Seed / bulk-ingest 5,000 parties + contacts + 50,000 invoices via bulk_save_objects
            t0 = time.perf_counter()
            parties = [
                Party(
                    company_id=company.id,
                    busy_party_code=f"L50K-P{i:05d}",
                    display_name=f"Wholesale Partner {i:05d}",
                    normalized_name=f"wholesale partner {i:05d}",
                    status=PartyStatus.ACTIVE,
                )
                for i in range(num_parties)
            ]
            db.bulk_save_objects(parties, return_defaults=True)
            db.flush()

            contacts = [
                PartyContact(
                    company_id=company.id,
                    party_id=p.id,
                    contact_name=f"Contact {idx}",
                    phone_e164=f"+97798{(idx % 89999999) + 10000000:08d}",
                    is_mobile_valid=True,
                    preferred_channel=ChannelType.WHATSAPP,
                    preferred_language=LanguageCode.EN,
                    consent_status=ConsentStatus.GRANTED,
                    opted_out=False,
                    is_primary=True,
                )
                for idx, p in enumerate(parties)
            ]
            db.bulk_save_objects(contacts)
            db.flush()

            today = date.today()
            total_invoices = num_parties * invoices_per_party
            chunk: list[Invoice] = []
            for idx, p in enumerate(parties):
                for k in range(invoices_per_party):
                    amt = Decimal("1500.00") + Decimal((idx % 20) * 50)
                    offset_days = -((idx + k) % 25) - 1
                    chunk.append(
                        Invoice(
                            company_id=company.id,
                            party_id=p.id,
                            busy_voucher_key=f"L50K-V-{idx:05d}-{k}",
                            invoice_number=f"INV-{idx:05d}-{k}",
                            invoice_date=today - timedelta(days=30),
                            due_date=today + timedelta(days=offset_days),
                            invoice_amount=amt,
                            busy_pending_amount=amt,
                            outstanding_amount=amt,
                            status=InvoiceStatus.OPEN,
                        )
                    )
                    if len(chunk) >= 5000:
                        db.bulk_save_objects(chunk)
                        db.flush()
                        chunk.clear()
            if chunk:
                db.bulk_save_objects(chunk)
                db.flush()
            db.commit()
            ingest_seconds = round(time.perf_counter() - t0, 3)

            # 2. Measure SQL-aggregated Owner Dashboard & paginated API endpoints
            app = create_app()
            limiter = RateLimiter(enable_redis=False)
            app.dependency_overrides[get_db] = lambda: db
            app.dependency_overrides[get_rate_limiter] = lambda: limiter

            dash_ms: list[float] = []
            inv_ms: list[float] = []
            party_ms: list[float] = []

            with TestClient(app) as client:
                lr = client.post(
                    "/api/v1/auth/login",
                    json={
                        "email": f"owner@{slug}.example.com",
                        "password": "BenchOwner@2026!",
                        "company_slug": slug,
                    },
                )
                assert lr.status_code == 200, lr.text

                # Warm once then time 8 requests each
                build_owner_dashboard(db, company_id=company.id)
                for _ in range(8):
                    s = time.perf_counter()
                    r = client.get("/api/v1/reports/owner-dashboard")
                    assert r.status_code == 200
                    dash_ms.append((time.perf_counter() - s) * 1000.0)

                    s = time.perf_counter()
                    r2 = client.get("/api/v1/invoices/paged?page=1&page_size=25")
                    assert r2.status_code == 200
                    inv_ms.append((time.perf_counter() - s) * 1000.0)

                    s = time.perf_counter()
                    r3 = client.get("/api/v1/parties/paged?page=1&page_size=25")
                    assert r3.status_code == 200
                    party_ms.append((time.perf_counter() - s) * 1000.0)

            # 3. Measure Queue Enqueue + Dispatch (Thursday 10:45 NPT, non-holiday)
            bench_utc = datetime(2026, 12, 10, 5, 0, tzinfo=UTC)
            setting_row = db.execute(
                select(SystemSetting).where(SystemSetting.company_id == company.id)
            ).scalar_one()
            setting_row.last_successful_import_at = bench_utc
            db.commit()

            t_enq = time.perf_counter()
            enq_res = enqueue_notifications_from_policy(
                db,
                company_id=company.id,
                as_of_utc=bench_utc,
                use_ai_drafts=False,
                actor_user_id=owner.id,
                actor_role=owner.role.value,
            )
            enq_seconds = round(time.perf_counter() - t_enq, 3)

            t_proc = time.perf_counter()
            proc_res = process_company_queue(
                db,
                company_id=company.id,
                worker_id="load50k-bench",
                batch_size=queue_batch_size,
                now_utc=bench_utc,
            )
            proc_seconds = round(time.perf_counter() - t_proc, 3)

            return {
                "parties_seeded": num_parties,
                "invoices_seeded": total_invoices,
                "bulk_ingest_seconds": ingest_seconds,
                "ingest_rows_per_sec": round(
                    (num_parties + total_invoices) / max(ingest_seconds, 0.001), 1
                ),
                "owner_dashboard_ms": {
                    "median": round(statistics.median(dash_ms), 2),
                    "p95": _pct95(dash_ms),
                    "max": round(max(dash_ms), 2),
                },
                "invoices_page_ms": {
                    "median": round(statistics.median(inv_ms), 2),
                    "p95": _pct95(inv_ms),
                },
                "parties_page_ms": {
                    "median": round(statistics.median(party_ms), 2),
                    "p95": _pct95(party_ms),
                },
                "queue_enqueue": {
                    "evaluated_count": enq_res.evaluated_count,
                    "queued_notifications": enq_res.enqueued_queued_count,
                    "approval_notifications": enq_res.enqueued_approval_count,
                    "seconds": enq_seconds,
                },
                "queue_dispatch": {
                    "sent_count": proc_res.sent_count,
                    "seconds": proc_seconds,
                    "msgs_per_sec": round(proc_res.sent_count / max(proc_seconds, 0.001), 1),
                },
            }
    finally:
        parsed_url = make_url(db_url)
        admin_password = os.environ.get("MYSQL_ROOT_PASSWORD")
        cleanup_engine = (
            create_app_engine(
                parsed_url.set(username="root", password=admin_password).render_as_string(
                    hide_password=False
                )
            )
            if parsed_url.get_backend_name() == "mysql" and admin_password
            else engine
        )
        cleanup_factory = sessionmaker(bind=cleanup_engine, autocommit=False, autoflush=False)
        try:
            with cleanup_factory() as cleanup_db:
                temp_ids = list(
                    cleanup_db.execute(select(Company.id).where(Company.slug.like("load50k-%")))
                    .scalars()
                    .all()
                )
                if temp_ids:
                    for model in (
                        DeliveryEvent,
                        ApprovalTask,
                        Notification,
                        MessageTemplate,
                        PolicyDecision,
                        Policy,
                        ExceptionComment,
                        ExceptionRecord,
                        DailySummary,
                        Adjustment,
                        PaymentAllocation,
                        Payment,
                        Invoice,
                        ImportRowIssue,
                        ImportJob,
                        ColumnMapping,
                        DoNotContact,
                        PartyContact,
                        PartyMergeReview,
                        Party,
                        AuditChainHead,
                        AuditEvent,
                        RefreshToken,
                        SystemJob,
                        ProviderCredential,
                        Holiday,
                        SystemSetting,
                        User,
                    ):
                        cleanup_db.execute(delete(model).where(model.company_id.in_(temp_ids)))
                    cleanup_db.execute(delete(Company).where(Company.id.in_(temp_ids)))
                    cleanup_db.commit()
        finally:
            if cleanup_engine is not engine:
                cleanup_engine.dispose()
            engine.dispose()


if __name__ == "__main__":
    try:
        res = run_50k_load_benchmark()
        print(json.dumps(res, indent=2))
    except Exception as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}, indent=2), file=sys.stderr)
        sys.exit(1)
