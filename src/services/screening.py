"""Deterministic internal blocklist, duplicate, and shared-account screening."""

from typing import Any

from src.database.repository import VendorRepository
from src.models.schemas import CheckResult, CheckStatus, Severity, VendorSubmissionInput
from src.services.validation import normalize_account_number, normalize_identifier
from src.services.verification import compute_name_similarity
from src.settings import PolicyConfig
from src.utils.logger import fingerprint_account_number, mask_account_number, mask_gstin, mask_pan


def screen_internal_data(
    data: VendorSubmissionInput,
    policy: PolicyConfig,
    blocklist_entries: list[dict[str, Any]],
    existing_gstin_vendor: dict[str, Any] | None = None,
    existing_pan_vendors: list[dict[str, Any]] | None = None,
    existing_account_vendors: list[dict[str, Any]] | None = None,
) -> list[CheckResult]:
    """Evaluate blocklist, duplicate-vendor, and shared-bank-account rules."""
    results: list[CheckResult] = []
    norm_pan = normalize_identifier(data.pan)
    norm_gstin = normalize_identifier(data.gstin)

    # 1. Internal blocklist screening
    id_hit: dict[str, Any] | None = None
    name_hit: tuple[dict[str, Any], float] | None = None

    for entry in blocklist_entries:
        if not entry.get("active", True):
            continue
        match_type = entry.get("match_type")
        match_val = str(entry.get("match_value_normalized", "")).strip().upper()
        if match_type == "PAN" and match_val == norm_pan:
            id_hit = entry
            break
        if match_type == "GSTIN" and match_val == norm_gstin:
            id_hit = entry
            break
        if match_type == "LEGAL_NAME":
            score = compute_name_similarity(data.legal_name, match_val)
            if score >= policy.thresholds.blocklist_name_review:
                name_hit = (entry, score)

    if id_hit is not None:
        matched_type = id_hit.get("match_type", "ID")
        masked_val = mask_pan(norm_pan) if matched_type == "PAN" else mask_gstin(norm_gstin)
        results.append(
            CheckResult(
                check_code="BLOCKLIST_SCREEN",
                status=CheckStatus.FAIL,
                severity=Severity.BLOCKING,
                message=(
                    f"Exact {matched_type} match on internal blocklist "
                    f"({id_hit.get('reason', 'Policy block')})."
                ),
                submitted_value_masked=masked_val,
            )
        )
    elif name_hit is not None:
        entry, score = name_hit
        results.append(
            CheckResult(
                check_code="BLOCKLIST_SCREEN",
                status=CheckStatus.FAIL,
                severity=Severity.PENDING,
                message=(
                    f"Legal name closely matches internal blocklist entry ({score:.1f}%); "
                    "requires human compliance review."
                ),
                submitted_value_masked=data.legal_name,
                similarity_score=score,
            )
        )
    else:
        results.append(
            CheckResult(
                check_code="BLOCKLIST_SCREEN",
                status=CheckStatus.PASS,
                severity=Severity.INFO,
                message="No match found in internal blocklist (internal check only).",
            )
        )

    # 2. Duplicate GSTIN / PAN / shared bank account screening
    duplicate_issues: list[CheckResult] = []
    if existing_gstin_vendor is not None:
        duplicate_issues.append(
            CheckResult(
                check_code="DUPLICATE_SCREEN",
                status=CheckStatus.FAIL,
                severity=Severity.PENDING,
                message="GSTIN already belongs to an approved internal vendor.",
                submitted_value_masked=mask_gstin(norm_gstin),
            )
        )

    if existing_pan_vendors:
        other_pan = any(
            normalize_identifier(v.get("gstin")) != norm_gstin for v in existing_pan_vendors
        )
        if other_pan:
            duplicate_issues.append(
                CheckResult(
                    check_code="DUPLICATE_SCREEN",
                    status=CheckStatus.FAIL,
                    severity=Severity.PENDING,
                    message="PAN already exists under a different approved vendor.",
                    submitted_value_masked=mask_pan(norm_pan),
                )
            )

    if existing_account_vendors:
        other_acct = any(
            normalize_identifier(v.get("gstin")) != norm_gstin for v in existing_account_vendors
        )
        if other_acct:
            raw_acct = normalize_account_number(data.bank_account_number.get_secret_value())
            duplicate_issues.append(
                CheckResult(
                    check_code="DUPLICATE_SCREEN",
                    status=CheckStatus.FAIL,
                    severity=Severity.PENDING,
                    message="Bank account fingerprint is already registered to another vendor.",
                    submitted_value_masked=mask_account_number(raw_acct),
                )
            )

    if duplicate_issues:
        results.extend(duplicate_issues)
    else:
        results.append(
            CheckResult(
                check_code="DUPLICATE_SCREEN",
                status=CheckStatus.PASS,
                severity=Severity.INFO,
                message="No duplicate vendor or shared bank account detected.",
            )
        )

    return results


def run_internal_screening(
    data: VendorSubmissionInput,
    policy: PolicyConfig,
    repo: VendorRepository,
) -> list[CheckResult]:
    """Query repository records and evaluate deterministic internal screening rules."""
    norm_pan = normalize_identifier(data.pan)
    norm_gstin = normalize_identifier(data.gstin)
    account_fp = fingerprint_account_number(
        normalize_account_number(data.bank_account_number.get_secret_value())
    )

    blocklist_entries = repo.find_active_blocklist_matches(norm_pan, norm_gstin)
    existing_gstin = repo.find_vendor_by_gstin(norm_gstin)
    existing_pan = repo.find_vendor_by_pan(norm_pan)
    existing_account = repo.find_vendor_by_account_fingerprint(account_fp)

    return screen_internal_data(
        data=data,
        policy=policy,
        blocklist_entries=blocklist_entries,
        existing_gstin_vendor=existing_gstin,
        existing_pan_vendors=existing_pan,
        existing_account_vendors=existing_account,
    )
