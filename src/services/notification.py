"""Deterministic in-app notification builder and persistence delivery."""

from uuid import UUID

from src.database.repository import VendorRepository
from src.models.schemas import (
    Decision,
    DecisionResult,
    NotificationStatus,
    VendorSubmissionInput,
)
from src.utils.logger import mask_email


def build_notification_content(
    data: VendorSubmissionInput,
    decision: DecisionResult,
) -> tuple[str, str]:
    """Build deterministic subject and body strictly from DecisionResult."""
    if decision.decision == Decision.APPROVED:
        subject = f"Vendor Onboarding Approved — {data.legal_name}"
        body = (
            f"Hello {data.contact_name},\n\n"
            f"Your vendor onboarding submission for {data.legal_name} has been APPROVED "
            f"(policy v{decision.policy_version}).\n"
            "Note: All checks reflect internal consistency and policy verification only."
        )
        return subject, body

    if decision.decision == Decision.REJECTED:
        reasons = ", ".join(decision.reason_codes)
        actions = "\n".join(f"- {a}" for a in decision.corrective_actions)
        subject = f"Vendor Onboarding Rejected — {data.legal_name}"
        body = (
            f"Hello {data.contact_name},\n\n"
            f"Your vendor onboarding submission for {data.legal_name} has been REJECTED "
            f"(policy v{decision.policy_version}).\n"
            f"Reason codes: {reasons}\n\n"
            f"Next steps:\n{actions}"
        )
        return subject, body

    reasons = ", ".join(decision.reason_codes)
    actions = "\n".join(f"- {a}" for a in decision.corrective_actions)
    subject = f"Action Required: Vendor Onboarding Pending — {data.legal_name}"
    body = (
        f"Hello {data.contact_name},\n\n"
        f"Your vendor onboarding submission for {data.legal_name} is PENDING "
        f"(policy v{decision.policy_version}).\n"
        f"Reason codes: {reasons}\n\n"
        f"Required corrections:\n{actions}"
    )
    return subject, body


def deliver_in_app_notification(
    run_id: UUID,
    data: VendorSubmissionInput,
    decision: DecisionResult,
    repo: VendorRepository,
) -> UUID:
    """Persist a vendor-facing notification to the in-app inbox."""
    subject, body = build_notification_content(data, decision)
    recipient_masked = mask_email(str(data.contact_email)) or "[REDACTED]"
    return repo.save_notification(
        run_id=run_id,
        channel="IN_APP",
        recipient_masked=recipient_masked,
        subject=subject,
        body=body,
        status=NotificationStatus.DELIVERED,
    )
