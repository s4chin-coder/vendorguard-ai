"""Aggregate form, identifier, and uploaded-document validation."""

import re
from collections.abc import Iterable

from src.models.schemas import (
    DocumentType,
    Severity,
    UploadedDocument,
    ValidationIssue,
    VendorSubmissionInput,
)
from src.settings import PolicyConfig

_PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
_GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
_IFSC_RE = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_NON_ALNUM_RE = re.compile(r"[^A-Z0-9]+")
_ABBREVIATIONS = {
    "PVT": "PRIVATE",
    "LTD": "LIMITED",
}


def normalize_identifier(value: str | None) -> str:
    """Uppercase and strip all whitespace from an identifier."""
    if not value:
        return ""
    return re.sub(r"\s+", "", value).upper()


def normalize_account_number(value: str | None) -> str:
    """Remove spaces and hyphens from a bank account number."""
    if not value:
        return ""
    return re.sub(r"[\s-]+", "", value).strip()


def normalize_phone(value: str | None) -> str:
    """Normalize an Indian phone number to 10 digits when possible."""
    if not value:
        return ""
    digits = re.sub(r"\D+", "", value)
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits


def normalize_company_name(value: str | None) -> str:
    """Normalize legal/company names while expanding common Indian suffixes."""
    if not value:
        return ""
    cleaned = _NON_ALNUM_RE.sub(" ", value.upper()).strip()
    tokens = [_ABBREVIATIONS.get(tok, tok) for tok in cleaned.split()]
    return " ".join(tokens)


def normalize_bank_holder_name(value: str | None) -> str:
    """Conservatively normalize bank account holder names."""
    return normalize_company_name(value)


def is_valid_pan(value: str | None) -> bool:
    return bool(_PAN_RE.fullmatch(normalize_identifier(value)))


def is_valid_gstin(value: str | None) -> bool:
    return bool(_GSTIN_RE.fullmatch(normalize_identifier(value)))


def is_valid_ifsc(value: str | None) -> bool:
    return bool(_IFSC_RE.fullmatch(normalize_identifier(value)))


def is_valid_account_number(value: str | None, min_digits: int = 9, max_digits: int = 18) -> bool:
    normalized = normalize_account_number(value)
    return normalized.isdigit() and min_digits <= len(normalized) <= max_digits


def is_valid_indian_phone(value: str | None) -> bool:
    digits = normalize_phone(value)
    return len(digits) == 10 and digits[0] in {"6", "7", "8", "9"}


def is_valid_email(value: str | None) -> bool:
    if not value:
        return False
    return bool(_EMAIL_RE.fullmatch(value.strip()))


def gstin_matches_pan(gstin: str | None, pan: str | None) -> bool:
    """Verify characters 3-12 (0-indexed 2:12) of GSTIN equal PAN."""
    norm_gstin = normalize_identifier(gstin)
    norm_pan = normalize_identifier(pan)
    if len(norm_gstin) != 15 or len(norm_pan) != 10:
        return False
    return norm_gstin[2:12] == norm_pan


def validate_submission(
    data: VendorSubmissionInput,
    documents: Iterable[UploadedDocument],
    policy: PolicyConfig,
) -> list[ValidationIssue]:
    """Run aggregate (non-fail-fast) validation on form fields and uploaded PDFs."""
    issues: list[ValidationIssue] = []

    required_text_fields: list[tuple[str, str, str]] = [
        ("legal_name", data.legal_name, "Provide the vendor's registered legal name."),
        ("contact_name", data.contact_name, "Provide a primary contact name."),
        ("contact_phone", data.contact_phone, "Provide a 10-digit Indian contact phone number."),
        ("gstin", data.gstin, "Provide a valid 15-character GSTIN."),
        ("pan", data.pan, "Provide a valid 10-character PAN."),
        (
            "bank_account_holder_name",
            data.bank_account_holder_name,
            "Provide the bank account holder name.",
        ),
        (
            "bank_account_number",
            data.bank_account_number.get_secret_value(),
            "Provide the vendor bank account number.",
        ),
        ("ifsc", data.ifsc, "Provide a valid 11-character IFSC code."),
    ]

    blank_fields: set[str] = set()
    for field_name, raw_value, action in required_text_fields:
        if not raw_value or not raw_value.strip():
            blank_fields.add(field_name)
            issues.append(
                ValidationIssue(
                    code=f"REQ_{field_name.upper()}",
                    field=field_name,
                    severity=Severity.PENDING,
                    message=f"Mandatory field '{field_name}' is missing or blank.",
                    corrective_action=action,
                )
            )

    if not is_valid_email(str(data.contact_email)):
        issues.append(
            ValidationIssue(
                code="EMAIL_FORMAT",
                field="contact_email",
                severity=Severity.PENDING,
                message="Contact email format is invalid.",
                corrective_action="Provide a valid contact email address.",
            )
        )

    if "contact_phone" not in blank_fields and not is_valid_indian_phone(data.contact_phone):
        issues.append(
            ValidationIssue(
                code="PHONE_FORMAT",
                field="contact_phone",
                severity=Severity.PENDING,
                message="Contact phone must be a valid 10-digit Indian mobile/contact number.",
                corrective_action="Provide a valid 10-digit Indian phone number (optional +91).",
            )
        )

    pan_valid = "pan" not in blank_fields and is_valid_pan(data.pan)
    if "pan" not in blank_fields and not pan_valid:
        issues.append(
            ValidationIssue(
                code="PAN_FORMAT",
                field="pan",
                severity=Severity.PENDING,
                message="PAN format is invalid (format check only, not government verification).",
                corrective_action="Provide a valid 10-character PAN (e.g., ABCDE1234F).",
            )
        )

    gstin_valid = "gstin" not in blank_fields and is_valid_gstin(data.gstin)
    if "gstin" not in blank_fields and not gstin_valid:
        issues.append(
            ValidationIssue(
                code="GSTIN_FORMAT",
                field="gstin",
                severity=Severity.PENDING,
                message="GSTIN format is invalid (format check only, not government verification).",
                corrective_action="Provide a valid 15-character GSTIN.",
            )
        )

    if pan_valid and gstin_valid and not gstin_matches_pan(data.gstin, data.pan):
        issues.append(
            ValidationIssue(
                code="GSTIN_PAN_LINK",
                field="gstin",
                severity=Severity.PENDING,
                message="Embedded PAN in GSTIN does not match the submitted PAN.",
                corrective_action="Ensure the GSTIN belongs to the submitted PAN.",
            )
        )

    if "ifsc" not in blank_fields and not is_valid_ifsc(data.ifsc):
        issues.append(
            ValidationIssue(
                code="IFSC_FORMAT",
                field="ifsc",
                severity=Severity.PENDING,
                message="IFSC format is invalid (format check only).",
                corrective_action="Provide a valid 11-character IFSC (e.g., HDFC0001234).",
            )
        )

    raw_account = data.bank_account_number.get_secret_value()
    if "bank_account_number" not in blank_fields and not is_valid_account_number(
        raw_account,
        min_digits=policy.limits.account_min_digits,
        max_digits=policy.limits.account_max_digits,
    ):
        issues.append(
            ValidationIssue(
                code="ACCOUNT_FORMAT",
                field="bank_account_number",
                severity=Severity.PENDING,
                message=(
                    f"Bank account number must contain {policy.limits.account_min_digits}–"
                    f"{policy.limits.account_max_digits} digits."
                ),
                corrective_action="Provide a valid numeric bank account number.",
            )
        )

    doc_list = list(documents)
    present_types = {doc.expected_type for doc in doc_list}
    for required_type in (
        DocumentType.GST_CERTIFICATE,
        DocumentType.PAN_DOCUMENT,
        DocumentType.BANK_PROOF,
    ):
        if required_type not in present_types:
            issues.append(
                ValidationIssue(
                    code=f"REQ_DOC_{required_type.value}",
                    field="documents",
                    severity=Severity.PENDING,
                    message=f"Required document '{required_type.value}' is missing.",
                    corrective_action=f"Upload a machine-readable PDF for {required_type.value}.",
                )
            )

    max_bytes = policy.limits.max_pdf_mb * 1024 * 1024
    for doc in doc_list:
        is_pdf_mime = doc.mime_type.lower() == "application/pdf"
        is_pdf_ext = doc.original_filename.lower().endswith(".pdf")
        if not (is_pdf_mime and is_pdf_ext):
            issues.append(
                ValidationIssue(
                    code="PDF_FILE",
                    field="documents",
                    severity=Severity.PENDING,
                    message=f"Uploaded file '{doc.original_filename}' is not a valid PDF.",
                    corrective_action=f"Upload a valid PDF file for {doc.expected_type.value}.",
                )
            )
        if doc.byte_size <= 0 or doc.byte_size > max_bytes:
            issues.append(
                ValidationIssue(
                    code="PDF_FILE",
                    field="documents",
                    severity=Severity.PENDING,
                    message=(
                        f"Uploaded file '{doc.original_filename}' exceeds the "
                        f"{policy.limits.max_pdf_mb} MB size limit or is empty."
                    ),
                    corrective_action=f"Upload a PDF up to {policy.limits.max_pdf_mb} MB.",
                )
            )
        if doc.page_count > policy.limits.max_pdf_pages:
            issues.append(
                ValidationIssue(
                    code="PDF_FILE",
                    field="documents",
                    severity=Severity.PENDING,
                    message=(
                        f"Uploaded file '{doc.original_filename}' exceeds "
                        f"{policy.limits.max_pdf_pages} pages."
                    ),
                    corrective_action=f"Upload a PDF with at most {policy.limits.max_pdf_pages} pages.",
                )
            )

    return issues
