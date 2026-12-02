"""Deterministic cross-document and form-to-document verification checks."""

from rapidfuzz import fuzz

from src.models.schemas import (
    CheckResult,
    CheckStatus,
    DocumentExtraction,
    DocumentType,
    ExtractedValue,
    Severity,
    UploadedDocument,
    VendorSubmissionInput,
)
from src.services.validation import (
    normalize_account_number,
    normalize_bank_holder_name,
    normalize_company_name,
    normalize_identifier,
)
from src.settings import PolicyConfig
from src.utils.logger import mask_account_number, mask_gstin, mask_pan

_REQUIRED_FIELDS_BY_TYPE: dict[DocumentType, tuple[str, ...]] = {
    DocumentType.GST_CERTIFICATE: ("gstin", "legal_name"),
    DocumentType.PAN_DOCUMENT: ("pan", "legal_name"),
    DocumentType.BANK_PROOF: ("account_holder_name", "account_number", "ifsc"),
}


def compute_name_similarity(left: str, right: str) -> float:
    """Compute RapidFuzz token_sort_ratio after conservative company-name normalization."""
    norm_left = normalize_company_name(left)
    norm_right = normalize_company_name(right)
    if not norm_left or not norm_right:
        return 0.0
    if norm_left == norm_right:
        return 100.0
    return round(float(fuzz.token_sort_ratio(norm_left, norm_right)), 2)


def _has_usable_value(
    field: ExtractedValue | None,
    min_confidence: float,
) -> bool:
    return bool(
        field is not None
        and field.value
        and field.value.strip()
        and field.evidence is not None
        and field.confidence >= min_confidence
    )


def _index_extractions(
    documents: list[UploadedDocument],
    extractions: list[DocumentExtraction],
) -> tuple[dict[DocumentType, UploadedDocument], dict[DocumentType, DocumentExtraction]]:
    docs_by_type = {doc.expected_type: doc for doc in documents}
    ext_by_doc_id = {ext.document_id: ext for ext in extractions}
    ext_by_type: dict[DocumentType, DocumentExtraction] = {}
    for expected_type, doc in docs_by_type.items():
        if doc.document_id in ext_by_doc_id:
            ext_by_type[expected_type] = ext_by_doc_id[doc.document_id]
    return docs_by_type, ext_by_type


def _check_doc_types(
    docs_by_type: dict[DocumentType, UploadedDocument],
    ext_by_type: dict[DocumentType, DocumentExtraction],
    policy: PolicyConfig,
) -> list[CheckResult]:
    results: list[CheckResult] = []
    min_conf = policy.thresholds.doc_classification_confidence

    for expected_type in (
        DocumentType.GST_CERTIFICATE,
        DocumentType.PAN_DOCUMENT,
        DocumentType.BANK_PROOF,
    ):
        doc = docs_by_type.get(expected_type)
        ext = ext_by_type.get(expected_type)
        if doc is None or ext is None:
            results.append(
                CheckResult(
                    check_code="DOC_TYPE_MATCH",
                    status=CheckStatus.UNKNOWN,
                    severity=Severity.PENDING,
                    message=f"No usable extraction available for {expected_type.value}.",
                    document_id=doc.document_id if doc else None,
                )
            )
            continue

        if ext.classified_type == "UNKNOWN" or ext.classification_confidence < min_conf:
            diag = f" Warnings: {', '.join(ext.warnings)}." if ext.warnings else ""
            results.append(
                CheckResult(
                    check_code="DOC_TYPE_MATCH",
                    status=CheckStatus.UNKNOWN,
                    severity=Severity.PENDING,
                    message=(
                        f"Document in {expected_type.value} slot could not be confidently classified "
                        f"(classified={ext.classified_type}, confidence={ext.classification_confidence:.2f})."
                        f"{diag}"
                    ),
                    document_id=doc.document_id,
                )
            )
        elif ext.classified_type != expected_type:
            results.append(
                CheckResult(
                    check_code="DOC_TYPE_MATCH",
                    status=CheckStatus.FAIL,
                    severity=Severity.PENDING,
                    message=(
                        f"Wrong document uploaded in {expected_type.value} slot: "
                        f"detected {ext.classified_type}."
                    ),
                    submitted_value_masked=expected_type.value,
                    extracted_value_masked=str(ext.classified_type),
                    document_id=doc.document_id,
                )
            )
        else:
            results.append(
                CheckResult(
                    check_code="DOC_TYPE_MATCH",
                    status=CheckStatus.PASS,
                    severity=Severity.INFO,
                    message=f"Document in {expected_type.value} slot matched expected type.",
                    submitted_value_masked=expected_type.value,
                    extracted_value_masked=str(ext.classified_type),
                    document_id=doc.document_id,
                )
            )

    return results


def _check_mandatory_evidence(
    docs_by_type: dict[DocumentType, UploadedDocument],
    ext_by_type: dict[DocumentType, DocumentExtraction],
    policy: PolicyConfig,
) -> list[CheckResult]:
    results: list[CheckResult] = []
    min_conf = policy.thresholds.extraction_confidence

    for expected_type, required_fields in _REQUIRED_FIELDS_BY_TYPE.items():
        doc = docs_by_type.get(expected_type)
        ext = ext_by_type.get(expected_type)
        if doc is None or ext is None:
            results.append(
                CheckResult(
                    check_code="MANDATORY_EVIDENCE",
                    status=CheckStatus.UNKNOWN,
                    severity=Severity.PENDING,
                    message=f"Missing extracted evidence for {expected_type.value}.",
                    document_id=doc.document_id if doc else None,
                )
            )
            continue

        missing_or_low: list[str] = []
        for field_name in required_fields:
            extracted_field: ExtractedValue | None = getattr(ext, field_name, None)
            if not _has_usable_value(extracted_field, min_conf):
                missing_or_low.append(field_name)

        if missing_or_low:
            results.append(
                CheckResult(
                    check_code="MANDATORY_EVIDENCE",
                    status=CheckStatus.UNKNOWN,
                    severity=Severity.PENDING,
                    message=(
                        f"{expected_type.value} is missing high-confidence evidence for: "
                        f"{', '.join(missing_or_low)}."
                    ),
                    document_id=doc.document_id,
                )
            )
        else:
            results.append(
                CheckResult(
                    check_code="MANDATORY_EVIDENCE",
                    status=CheckStatus.PASS,
                    severity=Severity.INFO,
                    message=f"All mandatory fields extracted with evidence for {expected_type.value}.",
                    document_id=doc.document_id,
                )
            )

    return results


def _check_exact_identifier(
    check_code: str,
    submitted_raw: str,
    extracted_field: ExtractedValue | None,
    document_id: object,
    min_conf: float,
    mask_fn: object,
    label: str,
) -> CheckResult:
    submitted_masked = mask_fn(submitted_raw)  # type: ignore[operator]
    if not _has_usable_value(extracted_field, min_conf):
        return CheckResult(
            check_code=check_code,
            status=CheckStatus.UNKNOWN,
            severity=Severity.PENDING,
            message=f"{label} could not be reliably extracted from document.",
            submitted_value_masked=submitted_masked,
            document_id=document_id,  # type: ignore[arg-type]
        )

    assert extracted_field is not None and extracted_field.value is not None
    norm_sub = normalize_identifier(submitted_raw)
    norm_ext = normalize_identifier(extracted_field.value)
    extracted_masked = mask_fn(extracted_field.value)  # type: ignore[operator]

    if norm_sub == norm_ext:
        return CheckResult(
            check_code=check_code,
            status=CheckStatus.PASS,
            severity=Severity.INFO,
            message=f"Submitted {label} matches uploaded document.",
            submitted_value_masked=submitted_masked,
            extracted_value_masked=extracted_masked,
            document_id=document_id,  # type: ignore[arg-type]
            evidence=extracted_field.evidence,
        )

    return CheckResult(
        check_code=check_code,
        status=CheckStatus.FAIL,
        severity=Severity.PENDING,
        message=f"Submitted {label} does not match uploaded document.",
        submitted_value_masked=submitted_masked,
        extracted_value_masked=extracted_masked,
        document_id=document_id,  # type: ignore[arg-type]
        evidence=extracted_field.evidence,
    )


def _check_legal_name(
    data: VendorSubmissionInput,
    ext_by_type: dict[DocumentType, DocumentExtraction],
    policy: PolicyConfig,
) -> CheckResult:
    min_conf = policy.thresholds.extraction_confidence
    pass_thresh = policy.thresholds.legal_name_fuzzy_pass
    review_thresh = policy.thresholds.legal_name_fuzzy_review

    candidates: list[tuple[DocumentType, ExtractedValue]] = []
    for doc_type in (DocumentType.GST_CERTIFICATE, DocumentType.PAN_DOCUMENT):
        ext = ext_by_type.get(doc_type)
        if ext and _has_usable_value(ext.legal_name, min_conf):
            assert ext.legal_name is not None
            candidates.append((doc_type, ext.legal_name))

    if not candidates:
        return CheckResult(
            check_code="LEGAL_NAME_MATCH",
            status=CheckStatus.UNKNOWN,
            severity=Severity.PENDING,
            message="Legal name could not be extracted from tax documents.",
            submitted_value_masked=data.legal_name,
        )

    lowest_score = 100.0
    worst_doc_type, worst_field = candidates[0]
    for doc_type, field in candidates:
        assert field.value is not None
        score = compute_name_similarity(data.legal_name, field.value)
        if score < lowest_score:
            lowest_score = score
            worst_doc_type, worst_field = doc_type, field

    ext_id = ext_by_type[worst_doc_type].document_id
    if lowest_score >= pass_thresh:
        return CheckResult(
            check_code="LEGAL_NAME_MATCH",
            status=CheckStatus.PASS,
            severity=Severity.INFO,
            message=f"Legal name matches tax documents (similarity {lowest_score:.1f}%).",
            submitted_value_masked=data.legal_name,
            extracted_value_masked=worst_field.value,
            similarity_score=lowest_score,
            document_id=ext_id,
            evidence=worst_field.evidence,
        )

    if lowest_score >= review_thresh:
        return CheckResult(
            check_code="LEGAL_NAME_MATCH",
            status=CheckStatus.FAIL,
            severity=Severity.PENDING,
            message=(
                f"Legal name similarity ({lowest_score:.1f}%) is in human-review range "
                f"({review_thresh:.0f}–{pass_thresh:.0f}%)."
            ),
            submitted_value_masked=data.legal_name,
            extracted_value_masked=worst_field.value,
            similarity_score=lowest_score,
            document_id=ext_id,
            evidence=worst_field.evidence,
        )

    return CheckResult(
        check_code="LEGAL_NAME_MATCH",
        status=CheckStatus.FAIL,
        severity=Severity.PENDING,
        message=f"Legal name mismatch against {worst_doc_type.value} ({lowest_score:.1f}%).",
        submitted_value_masked=data.legal_name,
        extracted_value_masked=worst_field.value,
        similarity_score=lowest_score,
        document_id=ext_id,
        evidence=worst_field.evidence,
    )


def _check_bank_holder(
    data: VendorSubmissionInput,
    ext_by_type: dict[DocumentType, DocumentExtraction],
    policy: PolicyConfig,
) -> CheckResult:
    min_conf = policy.thresholds.extraction_confidence
    pass_thresh = policy.thresholds.bank_holder_fuzzy_pass

    form_score = compute_name_similarity(
        normalize_bank_holder_name(data.legal_name),
        normalize_bank_holder_name(data.bank_account_holder_name),
    )
    if form_score < pass_thresh:
        return CheckResult(
            check_code="BANK_HOLDER_MATCH",
            status=CheckStatus.FAIL,
            severity=Severity.PENDING,
            message=(
                f"Submitted bank account holder name does not match legal name "
                f"(similarity {form_score:.1f}%)."
            ),
            submitted_value_masked=data.legal_name,
            extracted_value_masked=data.bank_account_holder_name,
            similarity_score=form_score,
        )

    bank_ext = ext_by_type.get(DocumentType.BANK_PROOF)
    if bank_ext is None or not _has_usable_value(bank_ext.account_holder_name, min_conf):
        return CheckResult(
            check_code="BANK_HOLDER_MATCH",
            status=CheckStatus.UNKNOWN,
            severity=Severity.PENDING,
            message="Bank account holder name could not be extracted from bank proof.",
            submitted_value_masked=data.bank_account_holder_name,
            document_id=bank_ext.document_id if bank_ext else None,
        )

    assert bank_ext.account_holder_name is not None and bank_ext.account_holder_name.value is not None
    doc_score = compute_name_similarity(data.legal_name, bank_ext.account_holder_name.value)
    if doc_score >= pass_thresh:
        return CheckResult(
            check_code="BANK_HOLDER_MATCH",
            status=CheckStatus.PASS,
            severity=Severity.INFO,
            message=f"Bank account holder matches legal name ({doc_score:.1f}%).",
            submitted_value_masked=data.legal_name,
            extracted_value_masked=bank_ext.account_holder_name.value,
            similarity_score=doc_score,
            document_id=bank_ext.document_id,
            evidence=bank_ext.account_holder_name.evidence,
        )

    return CheckResult(
        check_code="BANK_HOLDER_MATCH",
        status=CheckStatus.FAIL,
        severity=Severity.PENDING,
        message=f"Bank proof account holder mismatch against legal name ({doc_score:.1f}%).",
        submitted_value_masked=data.legal_name,
        extracted_value_masked=bank_ext.account_holder_name.value,
        similarity_score=doc_score,
        document_id=bank_ext.document_id,
        evidence=bank_ext.account_holder_name.evidence,
    )


def cross_verify_submission(
    data: VendorSubmissionInput,
    documents: list[UploadedDocument],
    extractions: list[DocumentExtraction],
    policy: PolicyConfig,
) -> list[CheckResult]:
    """Run all deterministic cross-document and form-to-document checks."""
    docs_by_type, ext_by_type = _index_extractions(documents, extractions)
    min_conf = policy.thresholds.extraction_confidence

    results: list[CheckResult] = []
    results.extend(_check_doc_types(docs_by_type, ext_by_type, policy))
    results.extend(_check_mandatory_evidence(docs_by_type, ext_by_type, policy))

    pan_ext = ext_by_type.get(DocumentType.PAN_DOCUMENT)
    results.append(
        _check_exact_identifier(
            check_code="PAN_DOC_MATCH",
            submitted_raw=data.pan,
            extracted_field=pan_ext.pan if pan_ext else None,
            document_id=pan_ext.document_id if pan_ext else None,
            min_conf=min_conf,
            mask_fn=mask_pan,
            label="PAN",
        )
    )

    gst_ext = ext_by_type.get(DocumentType.GST_CERTIFICATE)
    results.append(
        _check_exact_identifier(
            check_code="GST_DOC_MATCH",
            submitted_raw=data.gstin,
            extracted_field=gst_ext.gstin if gst_ext else None,
            document_id=gst_ext.document_id if gst_ext else None,
            min_conf=min_conf,
            mask_fn=mask_gstin,
            label="GSTIN",
        )
    )

    results.append(_check_legal_name(data, ext_by_type, policy))
    results.append(_check_bank_holder(data, ext_by_type, policy))

    bank_ext = ext_by_type.get(DocumentType.BANK_PROOF)
    results.append(
        _check_exact_identifier(
            check_code="ACCOUNT_DOC_MATCH",
            submitted_raw=normalize_account_number(data.bank_account_number.get_secret_value()),
            extracted_field=bank_ext.account_number if bank_ext else None,
            document_id=bank_ext.document_id if bank_ext else None,
            min_conf=min_conf,
            mask_fn=mask_account_number,
            label="bank account number",
        )
    )

    results.append(
        _check_exact_identifier(
            check_code="IFSC_DOC_MATCH",
            submitted_raw=data.ifsc,
            extracted_field=bank_ext.ifsc if bank_ext else None,
            document_id=bank_ext.document_id if bank_ext else None,
            min_conf=min_conf,
            mask_fn=lambda v: normalize_identifier(v),
            label="IFSC",
        )
    )

    return results
