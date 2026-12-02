"""Typed LangGraph workflow state with reducer-backed collections."""

import operator
from datetime import datetime
from typing import Annotated, TypedDict
from uuid import UUID

from src.models.schemas import (
    CheckResult,
    DecisionResult,
    DocumentExtraction,
    PageAwareText,
    TechnicalError,
    UploadedDocument,
    ValidationIssue,
    VendorSubmissionInput,
    WorkflowStage,
)


class VendorOnboardingState(TypedDict, total=False):
    """Graph state passed across LangGraph nodes.

    Never store DB pools, LLM clients, raw PDF bytes, or secrets in this state.
    """

    run_id: UUID
    submission_id: UUID
    correlation_id: str
    input: VendorSubmissionInput
    documents: list[UploadedDocument]
    validation_issues: Annotated[list[ValidationIssue], operator.add]
    pdf_texts: dict[UUID, PageAwareText]
    extractions: list[DocumentExtraction]
    check_results: Annotated[list[CheckResult], operator.add]
    screening_results: Annotated[list[CheckResult], operator.add]
    decision: DecisionResult | None
    vendor_id: UUID | None
    notification_ids: list[UUID]
    warnings: Annotated[list[str], operator.add]
    technical_errors: Annotated[list[TechnicalError], operator.add]
    current_stage: WorkflowStage
    started_at: datetime
    completed_at: datetime | None
