"""Deterministic compliance decision engine (REJECTED > PENDING > APPROVED)."""

from src.models.schemas import (
    CheckResult,
    CheckStatus,
    Decision,
    DecisionResult,
    Severity,
    ValidationIssue,
)
from src.settings import PolicyConfig


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            ordered.append(item)
    return ordered


def decide(
    validation_issues: list[ValidationIssue],
    check_results: list[CheckResult],
    policy: PolicyConfig,
) -> DecisionResult:
    """Apply versioned deterministic decision policy with strict precedence."""
    blocking_checks = [
        c
        for c in check_results
        if c.severity == Severity.BLOCKING and c.status == CheckStatus.FAIL
    ]
    blocking_issues = [i for i in validation_issues if i.severity == Severity.BLOCKING]

    # 1. REJECTED always takes precedence
    if blocking_checks or blocking_issues:
        reasons = _dedupe(
            [c.check_code for c in blocking_checks] + [i.code for i in blocking_issues]
        )
        return DecisionResult(
            decision=Decision.REJECTED,
            policy_version=policy.policy_version,
            reason_codes=reasons,
            summary="Vendor onboarding rejected due to verified internal policy block.",
            corrective_actions=[
                "Contact procurement compliance if you believe this internal blocklist match is in error."
            ],
        )

    # 2. PENDING for any validation issue, failed check, or unknown check
    pending_issues = [
        i for i in validation_issues if i.severity in (Severity.PENDING, Severity.WARNING)
    ]
    non_passing_checks = [
        c for c in check_results if c.status in (CheckStatus.FAIL, CheckStatus.UNKNOWN)
    ]

    if pending_issues or non_passing_checks:
        reasons = _dedupe(
            [i.code for i in pending_issues] + [c.check_code for c in non_passing_checks]
        )
        actions = _dedupe(
            [i.corrective_action or i.message for i in pending_issues]
            + [c.message for c in non_passing_checks]
        )
        return DecisionResult(
            decision=Decision.PENDING,
            policy_version=policy.policy_version,
            reason_codes=reasons,
            summary=(
                "Vendor onboarding requires correction or review before approval "
                f"({len(reasons)} issue(s))."
            ),
            corrective_actions=actions,
        )

    # 3. Failsafe: every mandatory check in policy must have at least one PASS and no non-PASS
    passed_codes = {c.check_code for c in check_results if c.status == CheckStatus.PASS}
    missing_mandatory = [code for code in policy.mandatory_checks if code not in passed_codes]
    if missing_mandatory:
        return DecisionResult(
            decision=Decision.PENDING,
            policy_version=policy.policy_version,
            reason_codes=["INCOMPLETE_VERIFICATION", *missing_mandatory],
            summary="Verification incomplete; failsafe routed submission to PENDING.",
            corrective_actions=[
                f"Complete mandatory verification checks: {', '.join(missing_mandatory)}."
            ],
        )

    # 4. APPROVED only when all mandatory checks pass with no blocking or pending issues
    return DecisionResult(
        decision=Decision.APPROVED,
        policy_version=policy.policy_version,
        reason_codes=["ALL_MANDATORY_CHECKS_PASSED"],
        summary="All mandatory internal validation, cross-document, and screening checks passed.",
        corrective_actions=[],
    )
