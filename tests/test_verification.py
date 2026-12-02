"""Unit tests for cross-document verification and RapidFuzz name matching."""

from uuid import uuid4

from src.models.schemas import (
    CheckStatus,
    DocumentExtraction,
    DocumentType,
    ExtractedValue,
    SourceEvidence,
    UploadedDocument,
    VendorSubmissionInput,
)
from src.services.verification import compute_name_similarity, cross_verify_submission
from src.settings import load_policy


def _ev(excerpt: str) -> SourceEvidence:
    return SourceEvidence(page_number=1, excerpt=excerpt)


def _val(value: str, conf: float = 0.95) -> ExtractedValue:
    return ExtractedValue(value=value, confidence=conf, evidence=_ev(value))


def _happy_inputs() -> tuple[VendorSubmissionInput, list[UploadedDocument], list[DocumentExtraction]]:
    sub = VendorSubmissionInput(
        legal_name="Acme Tech Pvt. Ltd.",
        contact_name="Asha Rao",
        contact_email="asha@acmetech.example",
        contact_phone="9876543210",
        gstin="27ABCDE1234F1Z5",
        pan="ABCDE1234F",
        bank_account_holder_name="ACME TECH PRIVATE LIMITED",
        bank_account_number="123456789012",
        ifsc="HDFC0001234",
    )
    gst_doc = UploadedDocument(
        document_id=uuid4(),
        expected_type=DocumentType.GST_CERTIFICATE,
        original_filename="gst.pdf",
        mime_type="application/pdf",
        byte_size=1024,
        sha256="a" * 64,
        page_count=1,
    )
    pan_doc = UploadedDocument(
        document_id=uuid4(),
        expected_type=DocumentType.PAN_DOCUMENT,
        original_filename="pan.pdf",
        mime_type="application/pdf",
        byte_size=1024,
        sha256="b" * 64,
        page_count=1,
    )
    bank_doc = UploadedDocument(
        document_id=uuid4(),
        expected_type=DocumentType.BANK_PROOF,
        original_filename="bank.pdf",
        mime_type="application/pdf",
        byte_size=1024,
        sha256="c" * 64,
        page_count=1,
    )
    extractions = [
        DocumentExtraction(
            document_id=gst_doc.document_id,
            classified_type=DocumentType.GST_CERTIFICATE,
            classification_confidence=0.96,
            legal_name=_val("ACME TECH PRIVATE LIMITED"),
            gstin=_val("27ABCDE1234F1Z5"),
        ),
        DocumentExtraction(
            document_id=pan_doc.document_id,
            classified_type=DocumentType.PAN_DOCUMENT,
            classification_confidence=0.96,
            legal_name=_val("ACME TECH PVT LTD"),
            pan=_val("ABCDE1234F"),
        ),
        DocumentExtraction(
            document_id=bank_doc.document_id,
            classified_type=DocumentType.BANK_PROOF,
            classification_confidence=0.96,
            account_holder_name=_val("ACME TECH PRIVATE LIMITED"),
            account_number=_val("123456789012"),
            ifsc=_val("HDFC0001234"),
        ),
    ]
    return sub, [gst_doc, pan_doc, bank_doc], extractions


def test_name_normalization_and_similarity_boundaries() -> None:
    assert compute_name_similarity("Acme Pvt. Ltd.", "ACME PRIVATE LIMITED") == 100.0
    assert compute_name_similarity("Acme Tech Solutions", "Beta Tech Solutions") < 92.0


def test_cross_verify_happy_path_passes_all_and_masks_account() -> None:
    policy = load_policy()
    sub, docs, exts = _happy_inputs()
    results = cross_verify_submission(sub, docs, exts, policy)

    assert all(r.status == CheckStatus.PASS for r in results)
    acct_check = next(r for r in results if r.check_code == "ACCOUNT_DOC_MATCH")
    assert acct_check.submitted_value_masked == "••••••••9012"
    assert "123456789012" not in (acct_check.extracted_value_masked or "")


def test_cross_verify_wrong_document_slot_fails_doc_type_match() -> None:
    policy = load_policy()
    sub, docs, exts = _happy_inputs()
    # Bank proof uploaded in PAN slot
    exts[1].classified_type = DocumentType.BANK_PROOF
    exts[1].pan = None

    results = cross_verify_submission(sub, docs, exts, policy)
    doc_checks = [r for r in results if r.check_code == "DOC_TYPE_MATCH"]
    assert any(r.status == CheckStatus.FAIL for r in doc_checks)
    pan_check = next(r for r in results if r.check_code == "PAN_DOC_MATCH")
    assert pan_check.status == CheckStatus.UNKNOWN


def test_cross_verify_bank_holder_mismatch_fails() -> None:
    policy = load_policy()
    sub, docs, exts = _happy_inputs()
    exts[2].account_holder_name = _val("UNRELATED LOGISTICS LLP")

    results = cross_verify_submission(sub, docs, exts, policy)
    bank_holder = next(r for r in results if r.check_code == "BANK_HOLDER_MATCH")
    assert bank_holder.status == CheckStatus.FAIL
