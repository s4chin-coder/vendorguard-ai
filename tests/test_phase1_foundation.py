"""Phase 1 tests: config, schemas, masking logger, and optional DB connectivity."""

import io
import json
import logging
import os
from uuid import uuid4

import pytest
from pydantic import ValidationError

from src.database.connection import apply_schema, check_db_health, create_pool
from src.database.repository import VendorRepository
from src.models.schemas import (
    DocumentExtraction,
    DocumentType,
    ExtractedValue,
    RunStatus,
    SourceEvidence,
    VendorSubmissionInput,
    WorkflowStage,
)
from src.settings import Settings, load_blocklist, load_policy
from src.utils.logger import (
    JsonMaskingFormatter,
    fingerprint_account_number,
    mask_account_number,
    mask_email,
    mask_gstin,
    mask_pan,
    mask_phone,
)


def test_settings_requires_valid_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)

    with pytest.raises(ValidationError):
        Settings(_env_file=None, database_url="sqlite:///local.db")

    cfg = Settings(_env_file=None, database_url="postgresql://user:pass@localhost:5432/vg")
    assert cfg.database_url.startswith("postgresql://")
    assert cfg.max_pdf_mb == 5


def test_load_policy_and_blocklist() -> None:
    policy = load_policy()
    assert policy.policy_version == "1.0.0"
    assert policy.country_scope == "IN"
    assert "DOC_TYPE_MATCH" in policy.mandatory_checks

    blocklist = load_blocklist()
    assert len(blocklist.entries) >= 3
    assert any(e.match_type == "PAN" for e in blocklist.entries)


def test_extraction_schema_forbids_extra_fields() -> None:
    doc_id = uuid4()
    valid = DocumentExtraction(
        document_id=doc_id,
        classified_type=DocumentType.PAN_DOCUMENT,
        classification_confidence=0.95,
        pan=ExtractedValue(
            value="ABCDE1234F",
            confidence=0.98,
            evidence=SourceEvidence(page_number=1, excerpt="PAN: ABCDE1234F"),
        ),
    )
    assert valid.classified_type == DocumentType.PAN_DOCUMENT

    with pytest.raises(ValidationError):
        DocumentExtraction(
            document_id=doc_id,
            classified_type=DocumentType.PAN_DOCUMENT,
            classification_confidence=0.95,
            unexpected_field="should_fail",  # type: ignore[call-arg]
        )


def test_masking_and_fingerprinting() -> None:
    assert mask_account_number("123456789012") == "••••••••9012"
    assert mask_pan("abcde1234f") == "ABCDE••••F"
    assert mask_gstin("27abcde1234f1z5") == "27••••••••••1Z5"
    assert mask_email("finance@acme.in") == "f•••@acme.in"
    assert mask_phone("+91-9876543210") == "••••••••3210"

    fp1 = fingerprint_account_number("1234 5678-9012")
    fp2 = fingerprint_account_number("123456789012")
    assert fp1 == fp2
    assert len(fp1) == 64


def test_json_masking_formatter_redacts_sensitive_values() -> None:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonMaskingFormatter())

    logger = logging.getLogger("test_masking")
    logger.handlers = [handler]
    logger.setLevel(logging.INFO)
    logger.propagate = False

    logger.info(
        "Processing PAN ABCDE1234F and account 123456789012",
        extra={
            "context": {
                "pan": "ABCDE1234F",
                "gstin": "27ABCDE1234F1Z5",
                "bank_account_number": "123456789012",
                "openrouter_api_key": "sk-or-secret-123",
                "email": "vendor@acme.in",
            }
        },
    )

    raw_output = stream.getvalue()
    assert "ABCDE1234F" not in raw_output
    assert "27ABCDE1234F1Z5" not in raw_output
    assert "123456789012" not in raw_output
    assert "sk-or-secret-123" not in raw_output

    parsed = json.loads(raw_output)
    assert parsed["context"]["openrouter_api_key"] == "[REDACTED]"
    assert parsed["context"]["bank_account_number"] == "••••••••9012"


def test_database_connectivity_and_roundtrip_if_configured() -> None:
    from dotenv import load_dotenv

    load_dotenv()
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        pytest.skip("DATABASE_URL not set; skipping live PostgreSQL connectivity check")

    pool = create_pool(database_url, min_size=1, max_size=2)
    try:
        assert check_db_health(pool) is True
        apply_schema(pool)
        repo = VendorRepository(pool)

        submission_id = uuid4()
        run_id = uuid4()
        sub = VendorSubmissionInput(
            legal_name="Acme Synthetic Pvt Ltd",
            contact_name="Asha Rao",
            contact_email="asha@acme.example",
            contact_phone="9876543210",
            gstin="27ABCDE1234F1Z5",
            pan="ABCDE1234F",
            bank_account_holder_name="Acme Synthetic Pvt Ltd",
            bank_account_number="123456789012",
            ifsc="HDFC0001234",
        )
        repo.create_submission(submission_id, sub, "ACME SYNTHETIC PRIVATE LIMITED", "ACME SYNTHETIC PRIVATE LIMITED")
        repo.create_run(run_id, submission_id, "1.0", "1.0.0", "test-model")
        seq = repo.append_run_event(run_id, "RUN_STARTED", WorkflowStage.INITIALIZE_RUN, "COMPLETED")
        assert seq == 1
        repo.update_run_status(run_id, RunStatus.COMPLETED, WorkflowStage.FINALIZE_RUN)
        fetched = repo.get_run(run_id)
        assert fetched is not None
        assert fetched["status"] == "COMPLETED"
    finally:
        pool.close()
