"""Shared Pydantic v2 domain models and enums."""

from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr


class DocumentType(StrEnum):
    GST_CERTIFICATE = "GST_CERTIFICATE"
    PAN_DOCUMENT = "PAN_DOCUMENT"
    BANK_PROOF = "BANK_PROOF"


class Severity(StrEnum):
    INFO = "INFO"
    WARNING = "WARNING"
    PENDING = "PENDING"
    BLOCKING = "BLOCKING"


class CheckStatus(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    UNKNOWN = "UNKNOWN"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class Decision(StrEnum):
    APPROVED = "APPROVED"
    PENDING = "PENDING"
    REJECTED = "REJECTED"


class RunStatus(StrEnum):
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class WorkflowStage(StrEnum):
    INITIALIZE_RUN = "INITIALIZE_RUN"
    VALIDATE_SUBMISSION = "VALIDATE_SUBMISSION"
    EXTRACT_PDF_TEXT = "EXTRACT_PDF_TEXT"
    CLASSIFY_AND_EXTRACT = "CLASSIFY_AND_EXTRACT"
    CROSS_VERIFY = "CROSS_VERIFY"
    SCREEN_INTERNAL = "SCREEN_INTERNAL"
    DECIDE = "DECIDE"
    REGISTER_VENDOR = "REGISTER_VENDOR"
    PREPARE_NOTIFICATION = "PREPARE_NOTIFICATION"
    DELIVER_NOTIFICATION = "DELIVER_NOTIFICATION"
    FINALIZE_RUN = "FINALIZE_RUN"


class NotificationStatus(StrEnum):
    QUEUED = "QUEUED"
    SENT = "SENT"
    DELIVERED = "DELIVERED"
    FAILED = "FAILED"


class VendorSubmissionInput(BaseModel):
    """Validated vendor onboarding form input (country scoped to IN)."""

    country: Literal["IN"] = "IN"
    legal_name: str
    contact_name: str
    contact_email: EmailStr
    contact_phone: str
    gstin: str
    pan: str
    bank_account_holder_name: str
    bank_account_number: SecretStr
    ifsc: str


class UploadedDocument(BaseModel):
    """Metadata for a single uploaded PDF document."""

    document_id: UUID
    expected_type: DocumentType
    original_filename: str
    mime_type: str
    byte_size: int
    sha256: str
    storage_path: str | None = None
    page_count: int = 0


class PageText(BaseModel):
    """Extracted text for one PDF page."""

    page_number: int
    text: str


class PageAwareText(BaseModel):
    """Bounded, page-delimited PDF text extraction result."""

    document_id: UUID
    page_count: int
    total_chars: int
    pages: list[PageText] = Field(default_factory=list)
    usable: bool = True
    warnings: list[str] = Field(default_factory=list)


class SourceEvidence(BaseModel):
    """Verbatim source citation for an LLM-extracted field."""

    model_config = ConfigDict(extra="forbid")

    page_number: int = Field(..., ge=1)
    excerpt: str = Field(..., min_length=1, max_length=300)


class ExtractedValue(BaseModel):
    """Single nullable field extracted by the LLM with evidence."""

    model_config = ConfigDict(extra="forbid")

    value: str | None = None
    confidence: float = Field(..., ge=0.0, le=1.0)
    evidence: SourceEvidence | None = None


class DocumentExtraction(BaseModel):
    """Strict LLM structured output contract for one document."""

    model_config = ConfigDict(extra="forbid")

    document_id: UUID
    classified_type: DocumentType | Literal["UNKNOWN"]
    classification_confidence: float = Field(..., ge=0.0, le=1.0)
    legal_name: ExtractedValue | None = None
    pan: ExtractedValue | None = None
    gstin: ExtractedValue | None = None
    account_holder_name: ExtractedValue | None = None
    account_number: ExtractedValue | None = None
    ifsc: ExtractedValue | None = None
    warnings: list[str] = Field(default_factory=list, max_length=20)


class ValidationIssue(BaseModel):
    """Single aggregate validation finding."""

    code: str
    field: str | None = None
    severity: Severity
    message: str
    corrective_action: str | None = None


class CheckResult(BaseModel):
    """Result of a deterministic verification or screening check."""

    check_code: str
    status: CheckStatus
    severity: Severity
    message: str
    submitted_value_masked: str | None = None
    extracted_value_masked: str | None = None
    similarity_score: float | None = None
    document_id: UUID | None = None
    evidence: SourceEvidence | None = None


class DecisionResult(BaseModel):
    """Deterministic final compliance decision."""

    decision: Decision
    policy_version: str
    reason_codes: list[str] = Field(default_factory=list)
    summary: str
    corrective_actions: list[str] = Field(default_factory=list)


class TechnicalError(BaseModel):
    """Non-business runtime error recorded safely in state."""

    stage: WorkflowStage
    error_code: str
    message: str
    retryable: bool = False
    occurred_at: datetime
