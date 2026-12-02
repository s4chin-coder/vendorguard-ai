"""Phase 6 database & repository integration tests against PostgreSQL."""

import os
from uuid import UUID, uuid4

import pytest
from dotenv import load_dotenv

from src.database.connection import apply_schema, check_db_health, create_pool
from src.database.repository import VendorRepository
from src.models.schemas import (
    CheckResult,
    CheckStatus,
    Decision,
    DecisionResult,
    NotificationStatus,
    RunStatus,
    Severity,
    VendorSubmissionInput,
    WorkflowStage,
)
from src.settings import load_blocklist
from src.utils.logger import fingerprint_account_number


@pytest.fixture()
def pg_repo() -> VendorRepository:
    load_dotenv()
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        pytest.skip("DATABASE_URL not set; skipping PostgreSQL integration tests")
    pool = create_pool(database_url, min_size=1, max_size=2)
    apply_schema(pool)
    repo = VendorRepository(pool)
    repo.seed_blocklist(load_blocklist().entries)
    yield repo  # type: ignore[misc]
    pool.close()


def _cleanup(repo: VendorRepository, submission_id: UUID, gstin: str) -> None:
    with repo._pool.connection() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM vendors WHERE gstin = %s;", (gstin,))
        cur.execute("DELETE FROM submissions WHERE id = %s;", (submission_id,))
        conn.commit()


def test_schema_health_and_blocklist_query(pg_repo: VendorRepository) -> None:
    assert check_db_health(pg_repo._pool) is True
    hits = pg_repo.find_active_blocklist_matches("ZZZZZ9999Z", "27ABCDE1234F1Z5")
    assert len(hits) >= 1
    assert any(h["match_type"] == "PAN" for h in hits)


def test_run_events_checks_decision_and_vendor_queries(pg_repo: VendorRepository) -> None:
    submission_id = uuid4()
    run_id = uuid4()
    test_gstin = "27TESTD1234F1Z9"
    test_pan = "TESTD1234F"
    raw_acct = "776655443322"
    acct_fp = fingerprint_account_number(raw_acct)

    _cleanup(pg_repo, submission_id, test_gstin)
    sub = VendorSubmissionInput(
        legal_name="Delta Synthetic Pvt Ltd",
        contact_name="Neha Kapur",
        contact_email="neha@delta.example",
        contact_phone="9876501234",
        gstin=test_gstin,
        pan=test_pan,
        bank_account_holder_name="Delta Synthetic Pvt Ltd",
        bank_account_number=raw_acct,
        ifsc="HDFC0009999",
    )

    try:
        pg_repo.create_submission(
            submission_id,
            sub,
            "DELTA SYNTHETIC PRIVATE LIMITED",
            "DELTA SYNTHETIC PRIVATE LIMITED",
        )
        pg_repo.create_run(run_id, submission_id, "1.0.0", "1.0.0", "test-model")
        s1 = pg_repo.append_run_event(run_id, "RUN_STARTED", WorkflowStage.INITIALIZE_RUN, "COMPLETED")
        s2 = pg_repo.append_run_event(run_id, "RUN_COMPLETED", WorkflowStage.FINALIZE_RUN, "COMPLETED")
        assert (s1, s2) == (1, 2)

        pg_repo.save_check_results(
            run_id,
            [
                CheckResult(
                    check_code="ACCOUNT_DOC_MATCH",
                    status=CheckStatus.PASS,
                    severity=Severity.INFO,
                    message="Account matched.",
                    submitted_value_masked="••••••••3322",
                    extracted_value_masked="••••••••3322",
                )
            ],
        )
        pg_repo.save_decision(
            run_id,
            DecisionResult(
                decision=Decision.APPROVED,
                policy_version="1.0.0",
                reason_codes=["ALL_MANDATORY_CHECKS_PASSED"],
                summary="Approved.",
            ),
        )
        pg_repo.upsert_approved_vendor(
            submission_id,
            sub.legal_name,
            "DELTA SYNTHETIC PRIVATE LIMITED",
            test_gstin,
            test_pan,
            acct_fp,
            "3322",
            sub.ifsc,
        )
        pg_repo.save_notification(
            run_id,
            "IN_APP",
            "n•••@delta.example",
            "Approved",
            "Approved body",
            NotificationStatus.DELIVERED,
        )
        pg_repo.update_run_status(
            run_id,
            RunStatus.COMPLETED,
            WorkflowStage.FINALIZE_RUN,
            decision="APPROVED",
            decision_summary="Approved.",
        )

        assert pg_repo.find_vendor_by_gstin(test_gstin) is not None
        assert len(pg_repo.find_vendor_by_pan(test_pan)) == 1
        assert len(pg_repo.find_vendor_by_account_fingerprint(acct_fp)) == 1
        assert len(pg_repo.get_run_events(run_id)) == 2
        assert len(pg_repo.get_check_results(run_id)) == 1
        assert pg_repo.get_decision(run_id) is not None
    finally:
        _cleanup(pg_repo, submission_id, test_gstin)
