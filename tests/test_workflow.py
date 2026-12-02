"""End-to-end LangGraph workflow integration tests against real PostgreSQL and PDFs."""

import hashlib
import json
import os
import re
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from dotenv import load_dotenv

from src.database.connection import apply_schema, create_pool
from src.database.repository import VendorRepository
from src.models.schemas import (
    Decision,
    DocumentExtraction,
    DocumentType,
    ExtractedValue,
    PageAwareText,
    SourceEvidence,
    UploadedDocument,
    VendorSubmissionInput,
)
from src.settings import Settings, load_blocklist, load_policy
from src.workflow.graph import run_onboarding
from src.workflow.nodes import WorkflowDependencies

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def _load_scenario(name: str) -> tuple[VendorSubmissionInput, list[UploadedDocument]]:
    scenarios = json.loads((FIXTURES_DIR / "submissions.json").read_text(encoding="utf-8"))
    scenario = scenarios[name]
    data = VendorSubmissionInput(**scenario["input"])
    docs: list[UploadedDocument] = []
    for slot_name, rel_path in scenario["documents"].items():
        path = FIXTURES_DIR / rel_path
        raw = path.read_bytes()
        docs.append(
            UploadedDocument(
                document_id=uuid4(),
                expected_type=DocumentType(slot_name),
                original_filename=path.name,
                mime_type="application/pdf",
                byte_size=len(raw),
                sha256=hashlib.sha256(raw).hexdigest(),
                storage_path=str(path),
                page_count=1,
            )
        )
    return data, docs


def _deterministic_pdf_extractor(
    page_text: PageAwareText,
    expected_type: DocumentType,
    _client: object,
    _model: str,
) -> DocumentExtraction:
    """Deterministic test extractor that parses real PyMuPDF text without external HTTP."""
    text = "\n".join(p.text for p in page_text.pages)

    def _ev(line_match: str) -> SourceEvidence:
        return SourceEvidence(page_number=1, excerpt=line_match.strip())

    if "FORM GST REG-06" in text:
        gstin_m = re.search(r"(?:Registration Number \(GSTIN\)|GSTIN):\s*([A-Z0-9]{15})", text)
        name_m = re.search(r"Legal Name:\s*(.+)", text)
        return DocumentExtraction(
            document_id=page_text.document_id,
            classified_type=DocumentType.GST_CERTIFICATE,
            classification_confidence=0.98,
            gstin=(
                ExtractedValue(value=gstin_m.group(1), confidence=0.98, evidence=_ev(gstin_m.group(0)))
                if gstin_m
                else None
            ),
            legal_name=(
                ExtractedValue(value=name_m.group(1).strip(), confidence=0.98, evidence=_ev(name_m.group(0)))
                if name_m
                else None
            ),
        )

    if "INCOME TAX DEPARTMENT" in text:
        pan_m = re.search(r"(?:Permanent Account Number \(PAN\)|PAN):\s*([A-Z0-9]{10})", text)
        name_m = re.search(r"Name:\s*(.+)", text)
        return DocumentExtraction(
            document_id=page_text.document_id,
            classified_type=DocumentType.PAN_DOCUMENT,
            classification_confidence=0.98,
            pan=(
                ExtractedValue(value=pan_m.group(1), confidence=0.98, evidence=_ev(pan_m.group(0)))
                if pan_m
                else None
            ),
            legal_name=(
                ExtractedValue(value=name_m.group(1).strip(), confidence=0.98, evidence=_ev(name_m.group(0)))
                if name_m
                else None
            ),
        )

    if "BANK ACCOUNT" in text or "IFSC" in text:
        holder_m = re.search(r"Account Holder Name:\s*(.+)", text)
        acct_m = re.search(r"Account Number:\s*(\d+)", text)
        ifsc_m = re.search(r"(?:IFSC Code|IFSC):\s*([A-Z0-9]{11})", text)
        return DocumentExtraction(
            document_id=page_text.document_id,
            classified_type=DocumentType.BANK_PROOF,
            classification_confidence=0.98,
            account_holder_name=(
                ExtractedValue(value=holder_m.group(1).strip(), confidence=0.98, evidence=_ev(holder_m.group(0)))
                if holder_m
                else None
            ),
            account_number=(
                ExtractedValue(value=acct_m.group(1), confidence=0.98, evidence=_ev(acct_m.group(0)))
                if acct_m
                else None
            ),
            ifsc=(
                ExtractedValue(value=ifsc_m.group(1), confidence=0.98, evidence=_ev(ifsc_m.group(0)))
                if ifsc_m
                else None
            ),
        )

    return DocumentExtraction(
        document_id=page_text.document_id,
        classified_type="UNKNOWN",
        classification_confidence=0.0,
    )


@pytest.fixture()
def db_repo() -> tuple[VendorRepository, Settings]:
    load_dotenv()
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        pytest.skip("DATABASE_URL not set; skipping workflow DB integration tests")

    settings = Settings()
    pool = create_pool(database_url, min_size=1, max_size=2)
    apply_schema(pool)
    repo = VendorRepository(pool)
    repo.seed_blocklist(load_blocklist().entries)
    yield repo, settings  # type: ignore[misc]
    pool.close()


def _cleanup_test_records(repo: VendorRepository, submission_id: UUID, gstin: str) -> None:
    with repo._pool.connection() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM vendors WHERE gstin = %s;", (gstin,))
        cur.execute("DELETE FROM submissions WHERE id = %s;", (submission_id,))
        conn.commit()


def test_workflow_happy_path_persists_approved_vendor_and_audit(
    db_repo: tuple[VendorRepository, Settings],
) -> None:
    repo, settings = db_repo
    policy = load_policy()
    data, docs = _load_scenario("happy_path")
    _cleanup_test_records(repo, uuid4(), data.gstin)

    deps = WorkflowDependencies(
        repo=repo,
        policy=policy,
        settings=settings,
        llm_client=object(),  # type: ignore[arg-type]
        extractor_fn=_deterministic_pdf_extractor,
    )
    final_state = run_onboarding(data, docs, deps)
    try:
        assert final_state["decision"] is not None
        assert final_state["decision"].decision == Decision.APPROVED
        assert final_state["vendor_id"] is not None
        assert len(final_state["notification_ids"]) == 1

        run_row = repo.get_run(final_state["run_id"])
        assert run_row is not None
        assert run_row["status"] == "COMPLETED"
        assert run_row["decision"] == "APPROVED"

        events = repo.get_run_events(final_state["run_id"])
        event_types = [e["event_type"] for e in events]
        assert event_types[0] == "RUN_STARTED"
        assert "VENDOR_REGISTERED" in event_types
        assert "NOTIFICATION_DELIVERED" in event_types
        assert event_types[-1] == "RUN_COMPLETED"

        db_decision = repo.get_decision(final_state["run_id"])
        assert db_decision is not None and db_decision["decision"] == "APPROVED"
    finally:
        _cleanup_test_records(repo, final_state["submission_id"], data.gstin)


def test_workflow_abbreviation_match_routes_to_approved(
    db_repo: tuple[VendorRepository, Settings],
) -> None:
    repo, settings = db_repo
    policy = load_policy()
    data, docs = _load_scenario("abbreviation_match")
    _cleanup_test_records(repo, uuid4(), data.gstin)

    deps = WorkflowDependencies(
        repo=repo,
        policy=policy,
        settings=settings,
        llm_client=object(),  # type: ignore[arg-type]
        extractor_fn=_deterministic_pdf_extractor,
    )
    final_state = run_onboarding(data, docs, deps)
    try:
        assert final_state["decision"] is not None
        assert final_state["decision"].decision == Decision.APPROVED
        assert final_state["vendor_id"] is not None

        checks = repo.get_check_results(final_state["run_id"])
        legal_check = next(c for c in checks if c["check_code"] == "LEGAL_NAME_MATCH")
        assert legal_check["similarity_score"] == 100.0
    finally:
        _cleanup_test_records(repo, final_state["submission_id"], data.gstin)


def test_workflow_wrong_document_slot_routes_to_pending(
    db_repo: tuple[VendorRepository, Settings],
) -> None:
    repo, settings = db_repo
    policy = load_policy()
    data, docs = _load_scenario("wrong_document")
    deps = WorkflowDependencies(
        repo=repo,
        policy=policy,
        settings=settings,
        llm_client=object(),  # type: ignore[arg-type]
        extractor_fn=_deterministic_pdf_extractor,
    )
    final_state = run_onboarding(data, docs, deps)
    try:
        assert final_state["decision"] is not None
        assert final_state["decision"].decision == Decision.PENDING
        assert final_state["vendor_id"] is None
        assert "DOC_TYPE_MATCH" in final_state["decision"].reason_codes
    finally:
        _cleanup_test_records(repo, final_state["submission_id"], data.gstin)


def test_workflow_bank_mismatch_routes_to_pending(
    db_repo: tuple[VendorRepository, Settings],
) -> None:
    repo, settings = db_repo
    policy = load_policy()
    data, docs = _load_scenario("bank_mismatch")
    deps = WorkflowDependencies(
        repo=repo,
        policy=policy,
        settings=settings,
        llm_client=object(),  # type: ignore[arg-type]
        extractor_fn=_deterministic_pdf_extractor,
    )
    final_state = run_onboarding(data, docs, deps)
    try:
        assert final_state["decision"] is not None
        assert final_state["decision"].decision == Decision.PENDING
        assert "BANK_HOLDER_MATCH" in final_state["decision"].reason_codes
        assert final_state["vendor_id"] is None
    finally:
        _cleanup_test_records(repo, final_state["submission_id"], data.gstin)


def test_workflow_blocklist_match_routes_to_rejected(
    db_repo: tuple[VendorRepository, Settings],
) -> None:
    repo, settings = db_repo
    policy = load_policy()
    data, docs = _load_scenario("blocklist_hit")
    deps = WorkflowDependencies(
        repo=repo,
        policy=policy,
        settings=settings,
        llm_client=object(),  # type: ignore[arg-type]
        extractor_fn=_deterministic_pdf_extractor,
    )
    final_state = run_onboarding(data, docs, deps)
    try:
        assert final_state["decision"] is not None
        assert final_state["decision"].decision == Decision.REJECTED
        assert "BLOCKLIST_SCREEN" in final_state["decision"].reason_codes
        assert final_state["vendor_id"] is None

        events = repo.get_run_events(final_state["run_id"])
        assert any(e["event_type"] == "REJECTION_PREPARED" for e in events)
    finally:
        _cleanup_test_records(repo, final_state["submission_id"], data.gstin)


def test_workflow_unreadable_pdf_processes_usable_docs_and_routes_to_pending(
    db_repo: tuple[VendorRepository, Settings],
) -> None:
    repo, settings = db_repo
    policy = load_policy()
    data, docs = _load_scenario("unreadable_pdf")
    deps = WorkflowDependencies(
        repo=repo,
        policy=policy,
        settings=settings,
        llm_client=object(),  # type: ignore[arg-type]
        extractor_fn=_deterministic_pdf_extractor,
    )
    final_state = run_onboarding(data, docs, deps)
    try:
        assert len(final_state["extractions"]) == 2
        assert final_state["decision"] is not None
        assert final_state["decision"].decision == Decision.PENDING
        assert final_state["vendor_id"] is None
    finally:
        _cleanup_test_records(repo, final_state["submission_id"], data.gstin)


def test_workflow_missing_documents_still_screens_and_routes_to_pending(
    db_repo: tuple[VendorRepository, Settings],
) -> None:
    repo, settings = db_repo
    policy = load_policy()
    data, _ = _load_scenario("happy_path")
    deps = WorkflowDependencies(
        repo=repo,
        policy=policy,
        settings=settings,
        llm_client=object(),  # type: ignore[arg-type]
        extractor_fn=_deterministic_pdf_extractor,
    )
    final_state = run_onboarding(data, [], deps)
    try:
        assert final_state["decision"] is not None
        assert final_state["decision"].decision == Decision.PENDING
        assert final_state["vendor_id"] is None
        assert "REQ_DOC_GST_CERTIFICATE" in final_state["decision"].reason_codes
        assert "REQ_DOC_PAN_DOCUMENT" in final_state["decision"].reason_codes
        assert "REQ_DOC_BANK_PROOF" in final_state["decision"].reason_codes

        events = repo.get_run_events(final_state["run_id"])
        assert any(e["event_type"] == "SCREENING_COMPLETED" for e in events)
    finally:
        _cleanup_test_records(repo, final_state["submission_id"], data.gstin)


def test_workflow_llm_failure_routes_to_pending_and_masks_sensitive_data(
    db_repo: tuple[VendorRepository, Settings],
) -> None:
    repo, settings = db_repo
    policy = load_policy()
    data, docs = _load_scenario("happy_path")

    def _failing_extractor(
        page_text: PageAwareText,
        _expected_type: DocumentType,
        _client: object,
        _model: str,
    ) -> DocumentExtraction:
        return DocumentExtraction(
            document_id=page_text.document_id,
            classified_type="UNKNOWN",
            classification_confidence=0.0,
            warnings=["LLM_EXTRACTION_FAILED:LLM_TRANSIENT_APITimeoutError"],
        )

    deps = WorkflowDependencies(
        repo=repo,
        policy=policy,
        settings=settings,
        llm_client=object(),  # type: ignore[arg-type]
        extractor_fn=_failing_extractor,
    )
    final_state = run_onboarding(data, docs, deps)
    try:
        assert final_state["decision"] is not None
        assert final_state["decision"].decision == Decision.PENDING
        assert final_state["vendor_id"] is None

        raw_acct = data.bank_account_number.get_secret_value()
        checks = repo.get_check_results(final_state["run_id"])
        for chk in checks:
            assert raw_acct not in (chk.get("submitted_value_masked") or "")
            assert raw_acct not in (chk.get("extracted_value_masked") or "")
            assert raw_acct not in chk["message"]

        inbox = repo.get_inbox_notifications(limit=5)
        for msg in inbox:
            assert raw_acct not in msg["body"]
    finally:
        _cleanup_test_records(repo, final_state["submission_id"], data.gstin)


def test_workflow_duplicate_vendor_and_shared_account_routes_to_pending(
    db_repo: tuple[VendorRepository, Settings],
) -> None:
    repo, settings = db_repo
    policy = load_policy()
    data, docs = _load_scenario("happy_path")
    _cleanup_test_records(repo, uuid4(), data.gstin)

    deps = WorkflowDependencies(
        repo=repo,
        policy=policy,
        settings=settings,
        llm_client=object(),  # type: ignore[arg-type]
        extractor_fn=_deterministic_pdf_extractor,
    )
    first_state = run_onboarding(data, docs, deps)
    second_state = run_onboarding(data, docs, deps)
    try:
        assert first_state["decision"] is not None
        assert first_state["decision"].decision == Decision.APPROVED

        assert second_state["decision"] is not None
        assert second_state["decision"].decision == Decision.PENDING
        assert "DUPLICATE_SCREEN" in second_state["decision"].reason_codes
        assert second_state["vendor_id"] is None
    finally:
        _cleanup_test_records(repo, second_state["submission_id"], data.gstin)
        _cleanup_test_records(repo, first_state["submission_id"], data.gstin)
