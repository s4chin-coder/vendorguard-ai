"""Unit tests for aggregate validation and normalization."""

from uuid import uuid4

from src.models.schemas import DocumentType, UploadedDocument, VendorSubmissionInput
from src.services.validation import (
    gstin_matches_pan,
    is_valid_account_number,
    is_valid_gstin,
    is_valid_ifsc,
    is_valid_indian_phone,
    is_valid_pan,
    normalize_company_name,
    validate_submission,
)
from src.settings import load_policy


def _valid_submission(**overrides: object) -> VendorSubmissionInput:
    base: dict[str, object] = {
        "legal_name": "Acme Tech Pvt. Ltd.",
        "contact_name": "Asha Rao",
        "contact_email": "asha@acmetech.example",
        "contact_phone": "+91 9876543210",
        "gstin": "27ABCDE1234F1Z5",
        "pan": "ABCDE1234F",
        "bank_account_holder_name": "Acme Tech Private Limited",
        "bank_account_number": "123456789012",
        "ifsc": "HDFC0001234",
    }
    base.update(overrides)
    return VendorSubmissionInput(**base)  # type: ignore[arg-type]


def _valid_documents() -> list[UploadedDocument]:
    return [
        UploadedDocument(
            document_id=uuid4(),
            expected_type=doc_type,
            original_filename=f"{doc_type.value.lower()}.pdf",
            mime_type="application/pdf",
            byte_size=1024,
            sha256="a" * 64,
            page_count=1,
        )
        for doc_type in (
            DocumentType.GST_CERTIFICATE,
            DocumentType.PAN_DOCUMENT,
            DocumentType.BANK_PROOF,
        )
    ]


def test_identifier_format_validators() -> None:
    assert is_valid_pan("abcde1234f") is True
    assert is_valid_pan("ABCDE12345") is False

    assert is_valid_gstin("27ABCDE1234F1Z5") is True
    assert is_valid_gstin("27ABCDE1234F1A5") is False

    assert is_valid_ifsc("hdfc0001234") is True
    assert is_valid_ifsc("HDFC1001234") is False

    assert is_valid_account_number("1234 5678 9012") is True
    assert is_valid_account_number("12345") is False

    assert is_valid_indian_phone("+91-9876543210") is True
    assert is_valid_indian_phone("1234567890") is False


def test_gstin_pan_link_and_name_normalization() -> None:
    assert gstin_matches_pan("27ABCDE1234F1Z5", "ABCDE1234F") is True
    assert gstin_matches_pan("27ZZZZZ9999Z1Z5", "ABCDE1234F") is False
    assert normalize_company_name("Acme Pvt. Ltd.") == "ACME PRIVATE LIMITED"


def test_validate_submission_happy_path_has_no_issues() -> None:
    policy = load_policy()
    issues = validate_submission(_valid_submission(), _valid_documents(), policy)
    assert issues == []


def test_validate_submission_aggregates_all_errors() -> None:
    policy = load_policy()
    bad_sub = _valid_submission(
        legal_name="   ",
        contact_phone="12345",
        pan="BADPAN",
        gstin="BADGSTIN",
        ifsc="BADIFSC",
        bank_account_number="123",
    )
    bad_docs = _valid_documents()[:2]  # missing BANK_PROOF
    bad_docs[0].mime_type = "image/png"
    bad_docs[0].original_filename = "gst.png"

    issues = validate_submission(bad_sub, bad_docs, policy)
    codes = {i.code for i in issues}

    assert "REQ_LEGAL_NAME" in codes
    assert "PHONE_FORMAT" in codes
    assert "PAN_FORMAT" in codes
    assert "GSTIN_FORMAT" in codes
    assert "IFSC_FORMAT" in codes
    assert "ACCOUNT_FORMAT" in codes
    assert "REQ_DOC_BANK_PROOF" in codes
    assert "PDF_FILE" in codes


def test_validate_submission_detects_gstin_pan_mismatch() -> None:
    policy = load_policy()
    sub = _valid_submission(gstin="27ZZZZZ9999Z1Z5", pan="ABCDE1234F")
    issues = validate_submission(sub, _valid_documents(), policy)
    assert any(i.code == "GSTIN_PAN_LINK" for i in issues)
