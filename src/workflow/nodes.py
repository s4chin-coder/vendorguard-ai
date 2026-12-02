"""Thin LangGraph node factories delegating to domain services and repository."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from openai import OpenAI

from src.database.repository import VendorRepository
from src.models.schemas import (
    DocumentExtraction,
    DocumentType,
    PageAwareText,
    RunStatus,
    WorkflowStage,
)
from src.models.state import VendorOnboardingState
from src.services.decision import decide
from src.services.document import extract_pdf_text
from src.services.extraction import extract_document_fields
from src.services.notification import deliver_in_app_notification
from src.services.screening import run_internal_screening
from src.services.validation import (
    normalize_account_number,
    normalize_bank_holder_name,
    normalize_company_name,
    validate_submission,
)
from src.services.verification import cross_verify_submission
from src.settings import PolicyConfig, Settings
from src.utils.logger import fingerprint_account_number, get_logger, mask_account_number

ExtractorFn = Callable[[PageAwareText, DocumentType, OpenAI, str], DocumentExtraction]


@dataclass(slots=True)
class WorkflowDependencies:
    """Injected runtime dependencies (never stored in LangGraph state)."""

    repo: VendorRepository
    policy: PolicyConfig
    settings: Settings
    llm_client: OpenAI | None = None
    graph_version: str = "1.0.0"
    extractor_fn: ExtractorFn = extract_document_fields


def build_nodes(deps: WorkflowDependencies) -> dict[str, Callable[[VendorOnboardingState], dict[str, Any]]]:
    """Construct thin node functions bound to injected dependencies."""
    logger = get_logger("workflow", deps.settings.log_level)

    def initialize_run(state: VendorOnboardingState) -> dict[str, Any]:
        run_id = state["run_id"]
        submission_id = state["submission_id"]
        data = state["input"]
        documents = state.get("documents", [])

        deps.repo.create_submission(
            submission_id=submission_id,
            data=data,
            normalized_legal_name=normalize_company_name(data.legal_name),
            normalized_bank_holder_name=normalize_bank_holder_name(data.bank_account_holder_name),
        )
        deps.repo.create_documents(submission_id, documents)
        deps.repo.create_run(
            run_id=run_id,
            submission_id=submission_id,
            graph_version=deps.graph_version,
            policy_version=deps.policy.policy_version,
            llm_model=deps.settings.openrouter_model,
        )
        deps.repo.append_run_event(
            run_id,
            "RUN_STARTED",
            WorkflowStage.INITIALIZE_RUN,
            "COMPLETED",
            {"document_count": len(documents)},
        )
        logger.info(
            "Workflow run initialized",
            extra={"context": {"run_id": str(run_id), "submission_id": str(submission_id)}},
        )
        return {"current_stage": WorkflowStage.INITIALIZE_RUN}

    def validate_node(state: VendorOnboardingState) -> dict[str, Any]:
        run_id = state["run_id"]
        issues = validate_submission(state["input"], state.get("documents", []), deps.policy)
        deps.repo.update_run_status(run_id, RunStatus.RUNNING, WorkflowStage.VALIDATE_SUBMISSION)
        deps.repo.append_run_event(
            run_id,
            "VALIDATION_COMPLETED",
            WorkflowStage.VALIDATE_SUBMISSION,
            "WARNING" if issues else "COMPLETED",
            {"issue_count": len(issues), "issue_codes": [i.code for i in issues]},
        )
        return {
            "validation_issues": issues,
            "current_stage": WorkflowStage.VALIDATE_SUBMISSION,
        }

    def extract_pdf_node(state: VendorOnboardingState) -> dict[str, Any]:
        run_id = state["run_id"]
        pdf_texts: dict[Any, PageAwareText] = {}
        warnings: list[str] = []

        for doc in state.get("documents", []):
            if not doc.storage_path:
                page_text = PageAwareText(
                    document_id=doc.document_id,
                    page_count=0,
                    total_chars=0,
                    usable=False,
                    warnings=["PDF_PATH_MISSING"],
                )
            else:
                page_text = extract_pdf_text(
                    document_id=doc.document_id,
                    pdf_source=doc.storage_path,
                    max_pdf_mb=deps.policy.limits.max_pdf_mb,
                    max_pdf_pages=deps.policy.limits.max_pdf_pages,
                    max_pdf_chars=deps.policy.limits.max_pdf_chars,
                )
            pdf_texts[doc.document_id] = page_text
            warnings.extend(page_text.warnings)

        usable_count = sum(1 for pt in pdf_texts.values() if pt.usable)
        deps.repo.update_run_status(run_id, RunStatus.RUNNING, WorkflowStage.EXTRACT_PDF_TEXT)
        deps.repo.append_run_event(
            run_id,
            "PDF_EXTRACTION_COMPLETED",
            WorkflowStage.EXTRACT_PDF_TEXT,
            "COMPLETED" if usable_count > 0 else "WARNING",
            {"usable_documents": usable_count, "total_documents": len(pdf_texts)},
        )
        return {
            "pdf_texts": pdf_texts,
            "warnings": warnings,
            "current_stage": WorkflowStage.EXTRACT_PDF_TEXT,
        }

    def classify_and_extract_node(state: VendorOnboardingState) -> dict[str, Any]:
        run_id = state["run_id"]
        pdf_texts = state.get("pdf_texts", {})
        extractions: list[DocumentExtraction] = []

        for doc in state.get("documents", []):
            page_text = pdf_texts.get(doc.document_id)
            if page_text is None or not page_text.usable:
                continue
            if deps.llm_client is None:
                extractions.append(
                    DocumentExtraction(
                        document_id=doc.document_id,
                        classified_type="UNKNOWN",
                        classification_confidence=0.0,
                        warnings=["LLM_CLIENT_NOT_CONFIGURED"],
                    )
                )
            else:
                if deps.extractor_fn is extract_document_fields:
                    extraction = extract_document_fields(
                        page_text,
                        doc.expected_type,
                        deps.llm_client,
                        deps.settings.openrouter_model,
                        max_tokens=deps.settings.openrouter_max_tokens,
                    )
                else:
                    extraction = deps.extractor_fn(
                        page_text,
                        doc.expected_type,
                        deps.llm_client,
                        deps.settings.openrouter_model,
                    )
                extractions.append(extraction)

        deps.repo.update_run_status(run_id, RunStatus.RUNNING, WorkflowStage.CLASSIFY_AND_EXTRACT)
        deps.repo.append_run_event(
            run_id,
            "LLM_EXTRACTION_COMPLETED",
            WorkflowStage.CLASSIFY_AND_EXTRACT,
            "COMPLETED",
            {"extracted_documents": len(extractions)},
        )
        return {
            "extractions": extractions,
            "current_stage": WorkflowStage.CLASSIFY_AND_EXTRACT,
        }

    def cross_verify_node(state: VendorOnboardingState) -> dict[str, Any]:
        run_id = state["run_id"]
        results = cross_verify_submission(
            data=state["input"],
            documents=state.get("documents", []),
            extractions=state.get("extractions", []),
            policy=deps.policy,
        )
        deps.repo.update_run_status(run_id, RunStatus.RUNNING, WorkflowStage.CROSS_VERIFY)
        deps.repo.append_run_event(
            run_id,
            "VERIFICATION_COMPLETED",
            WorkflowStage.CROSS_VERIFY,
            "COMPLETED",
            {"check_count": len(results)},
        )
        return {
            "check_results": results,
            "current_stage": WorkflowStage.CROSS_VERIFY,
        }

    def screen_internal_node(state: VendorOnboardingState) -> dict[str, Any]:
        run_id = state["run_id"]
        screening_results = run_internal_screening(
            data=state["input"],
            policy=deps.policy,
            repo=deps.repo,
        )
        deps.repo.update_run_status(run_id, RunStatus.RUNNING, WorkflowStage.SCREEN_INTERNAL)
        deps.repo.append_run_event(
            run_id,
            "SCREENING_COMPLETED",
            WorkflowStage.SCREEN_INTERNAL,
            "COMPLETED",
            {"screening_count": len(screening_results)},
        )
        return {
            "screening_results": screening_results,
            "current_stage": WorkflowStage.SCREEN_INTERNAL,
        }

    def decide_node(state: VendorOnboardingState) -> dict[str, Any]:
        run_id = state["run_id"]
        all_checks = list(state.get("check_results", [])) + list(state.get("screening_results", []))
        decision_result = decide(
            validation_issues=state.get("validation_issues", []),
            check_results=all_checks,
            policy=deps.policy,
        )
        deps.repo.save_check_results(run_id, all_checks)
        deps.repo.save_decision(run_id, decision_result)
        deps.repo.update_run_status(
            run_id,
            RunStatus.RUNNING,
            WorkflowStage.DECIDE,
            decision=decision_result.decision.value,
            decision_summary=decision_result.summary,
        )
        deps.repo.append_run_event(
            run_id,
            "DECISION_MADE",
            WorkflowStage.DECIDE,
            "COMPLETED",
            {
                "decision": decision_result.decision.value,
                "reason_codes": decision_result.reason_codes,
            },
        )
        return {
            "decision": decision_result,
            "current_stage": WorkflowStage.DECIDE,
        }

    def register_vendor_node(state: VendorOnboardingState) -> dict[str, Any]:
        run_id = state["run_id"]
        data = state["input"]
        raw_acct = normalize_account_number(data.bank_account_number.get_secret_value())
        vendor_id = deps.repo.upsert_approved_vendor(
            source_submission_id=state["submission_id"],
            legal_name=data.legal_name,
            normalized_legal_name=normalize_company_name(data.legal_name),
            gstin=data.gstin,
            pan=data.pan,
            account_fingerprint=fingerprint_account_number(raw_acct),
            account_last4=(mask_account_number(raw_acct) or "")[-4:],
            ifsc=data.ifsc,
        )
        deps.repo.update_run_status(run_id, RunStatus.RUNNING, WorkflowStage.REGISTER_VENDOR)
        deps.repo.append_run_event(
            run_id,
            "VENDOR_REGISTERED",
            WorkflowStage.REGISTER_VENDOR,
            "COMPLETED",
            {"vendor_id": str(vendor_id)},
        )
        return {
            "vendor_id": vendor_id,
            "current_stage": WorkflowStage.REGISTER_VENDOR,
        }

    def prepare_correction_node(state: VendorOnboardingState) -> dict[str, Any]:
        run_id = state["run_id"]
        deps.repo.update_run_status(run_id, RunStatus.RUNNING, WorkflowStage.PREPARE_NOTIFICATION)
        deps.repo.append_run_event(
            run_id,
            "CORRECTION_PREPARED",
            WorkflowStage.PREPARE_NOTIFICATION,
            "COMPLETED",
        )
        return {"current_stage": WorkflowStage.PREPARE_NOTIFICATION}

    def prepare_rejection_node(state: VendorOnboardingState) -> dict[str, Any]:
        run_id = state["run_id"]
        deps.repo.update_run_status(run_id, RunStatus.RUNNING, WorkflowStage.PREPARE_NOTIFICATION)
        deps.repo.append_run_event(
            run_id,
            "REJECTION_PREPARED",
            WorkflowStage.PREPARE_NOTIFICATION,
            "COMPLETED",
        )
        return {"current_stage": WorkflowStage.PREPARE_NOTIFICATION}

    def deliver_notification_node(state: VendorOnboardingState) -> dict[str, Any]:
        run_id = state["run_id"]
        decision_result = state["decision"]
        assert decision_result is not None
        notif_id = deliver_in_app_notification(
            run_id=run_id,
            data=state["input"],
            decision=decision_result,
            repo=deps.repo,
        )
        deps.repo.update_run_status(run_id, RunStatus.RUNNING, WorkflowStage.DELIVER_NOTIFICATION)
        deps.repo.append_run_event(
            run_id,
            "NOTIFICATION_DELIVERED",
            WorkflowStage.DELIVER_NOTIFICATION,
            "COMPLETED",
            {"notification_id": str(notif_id), "channel": "IN_APP"},
        )
        return {
            "notification_ids": [notif_id],
            "current_stage": WorkflowStage.DELIVER_NOTIFICATION,
        }

    def finalize_run_node(state: VendorOnboardingState) -> dict[str, Any]:
        run_id = state["run_id"]
        completed_at = datetime.now(UTC)
        decision_result = state.get("decision")
        deps.repo.update_run_status(
            run_id=run_id,
            status=RunStatus.COMPLETED,
            current_stage=WorkflowStage.FINALIZE_RUN,
            decision=decision_result.decision.value if decision_result else None,
            decision_summary=decision_result.summary if decision_result else None,
            completed_at=completed_at,
        )
        deps.repo.append_run_event(
            run_id,
            "RUN_COMPLETED",
            WorkflowStage.FINALIZE_RUN,
            "COMPLETED",
        )
        return {
            "completed_at": completed_at,
            "current_stage": WorkflowStage.FINALIZE_RUN,
        }

    return {
        "initialize_run": initialize_run,
        "validate_submission": validate_node,
        "extract_pdf_text": extract_pdf_node,
        "classify_and_extract_documents": classify_and_extract_node,
        "cross_verify": cross_verify_node,
        "screen_internal_data": screen_internal_node,
        "decide": decide_node,
        "register_vendor": register_vendor_node,
        "prepare_correction": prepare_correction_node,
        "prepare_rejection": prepare_rejection_node,
        "deliver_notification": deliver_notification_node,
        "finalize_run": finalize_run_node,
    }
