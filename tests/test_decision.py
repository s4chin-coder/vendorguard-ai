"""Unit tests for internal screening and deterministic decision precedence."""

from src.models.schemas import (
    CheckResult,
    CheckStatus,
    Decision,
    Severity,
    ValidationIssue,
    VendorSubmissionInput,
)
from src.services.decision import decide
from src.services.screening import screen_internal_data
from src.settings import load_policy


def _sub() -> VendorSubmissionInput:
    return VendorSubmissionInput(
        legal_name="Acme Tech Pvt. Ltd.",
        contact_name="Asha Rao",
        contact_email="asha@acmetech.example",
        contact_phone="9876543210",
        gstin="27ABCDE1234F1Z5",
        pan="ABCDE1234F",
        bank_account_holder_name="Acme Tech Private Limited",
        bank_account_number="123456789012",
        ifsc="HDFC0001234",
    )


def _all_mandatory_pass() -> list[CheckResult]:
    policy = load_policy()
    return [
        CheckResult(
            check_code=code,
            status=CheckStatus.PASS,
            severity=Severity.INFO,
            message=f"{code} passed.",
        )
        for code in policy.mandatory_checks
    ]


def test_decision_approved_when_all_mandatory_pass() -> None:
    policy = load_policy()
    result = decide([], _all_mandatory_pass(), policy)
    assert result.decision == Decision.APPROVED
    assert result.reason_codes == ["ALL_MANDATORY_CHECKS_PASSED"]


def test_decision_precedence_rejected_overrides_pending() -> None:
    policy = load_policy()
    checks = _all_mandatory_pass()
    checks.append(
        CheckResult(
            check_code="BLOCKLIST_SCREEN",
            status=CheckStatus.FAIL,
            severity=Severity.BLOCKING,
            message="Exact PAN match on internal blocklist.",
        )
    )
    issues = [
        ValidationIssue(
            code="PHONE_FORMAT",
            field="contact_phone",
            severity=Severity.PENDING,
            message="Invalid phone.",
        )
    ]
    result = decide(issues, checks, policy)
    assert result.decision == Decision.REJECTED
    assert "BLOCKLIST_SCREEN" in result.reason_codes


def test_decision_failsafe_pending_when_mandatory_check_missing() -> None:
    policy = load_policy()
    checks = [c for c in _all_mandatory_pass() if c.check_code != "IFSC_DOC_MATCH"]
    result = decide([], checks, policy)
    assert result.decision == Decision.PENDING
    assert "INCOMPLETE_VERIFICATION" in result.reason_codes
    assert "IFSC_DOC_MATCH" in result.reason_codes


def test_screening_blocklist_identifier_and_name_review() -> None:
    policy = load_policy()
    sub = _sub()

    id_hit = screen_internal_data(
        sub,
        policy,
        blocklist_entries=[
            {
                "match_type": "PAN",
                "match_value_normalized": "ABCDE1234F",
                "reason": "Fraud test",
                "active": True,
            }
        ],
    )
    bl_check = next(r for r in id_hit if r.check_code == "BLOCKLIST_SCREEN")
    assert bl_check.status == CheckStatus.FAIL
    assert bl_check.severity == Severity.BLOCKING

    name_hit = screen_internal_data(
        sub,
        policy,
        blocklist_entries=[
            {
                "match_type": "LEGAL_NAME",
                "match_value_normalized": "ACME TECH PRIVATE LIMITED",
                "reason": "Name review",
                "active": True,
            }
        ],
    )
    name_check = next(r for r in name_hit if r.check_code == "BLOCKLIST_SCREEN")
    assert name_check.status == CheckStatus.FAIL
    assert name_check.severity == Severity.PENDING


def test_screening_duplicate_and_shared_bank_account() -> None:
    policy = load_policy()
    sub = _sub()

    results = screen_internal_data(
        sub,
        policy,
        blocklist_entries=[],
        existing_gstin_vendor={"gstin": "27ABCDE1234F1Z5"},
        existing_account_vendors=[{"gstin": "29OTHER9999K1Z1"}],
    )
    dup_failures = [
        r for r in results if r.check_code == "DUPLICATE_SCREEN" and r.status == CheckStatus.FAIL
    ]
    assert len(dup_failures) == 2
