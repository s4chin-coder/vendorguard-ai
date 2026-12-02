"""OpenRouter LLM gateway for document classification and structured extraction."""

import json
import re
import time
from pathlib import Path
from typing import Any

from openai import (
    APIConnectionError,
    APIError,
    APITimeoutError,
    InternalServerError,
    OpenAI,
    RateLimitError,
)
from pydantic import ValidationError

from src.models.schemas import DocumentExtraction, DocumentType, ExtractedValue, PageAwareText
from src.utils.logger import get_logger

DEFAULT_PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "document_extract.txt"
_WS_RE = re.compile(r"\s+")
_EXTRACTED_FIELDS = (
    "legal_name",
    "pan",
    "gstin",
    "account_holder_name",
    "account_number",
    "ifsc",
)
_SCHEMA_HINT = """Required JSON structure:
{
  "classified_type": "GST_CERTIFICATE" | "PAN_DOCUMENT" | "BANK_PROOF" | "UNKNOWN",
  "classification_confidence": <float 0.0..1.0>,
  "legal_name": {"value": <string|null>, "confidence": <float>, "evidence": {"page_number": <int>, "excerpt": <string>}} | null,
  "pan": {"value": <string|null>, "confidence": <float>, "evidence": {"page_number": <int>, "excerpt": <string>}} | null,
  "gstin": {"value": <string|null>, "confidence": <float>, "evidence": {"page_number": <int>, "excerpt": <string>}} | null,
  "account_holder_name": {"value": <string|null>, "confidence": <float>, "evidence": {"page_number": <int>, "excerpt": <string>}} | null,
  "account_number": {"value": <string|null>, "confidence": <float>, "evidence": {"page_number": <int>, "excerpt": <string>}} | null,
  "ifsc": {"value": <string|null>, "confidence": <float>, "evidence": {"page_number": <int>, "excerpt": <string>}} | null,
  "warnings": [<string>]
}"""


def _normalize_ws(text: str) -> str:
    return _WS_RE.sub(" ", text).strip().casefold()


def verify_extraction_evidence(
    extraction: DocumentExtraction,
    page_text: PageAwareText,
) -> DocumentExtraction:
    """Verify every non-null extracted field has a matching verbatim excerpt in supplied pages."""
    page_map = {page.page_number: _normalize_ws(page.text) for page in page_text.pages}
    warnings = list(extraction.warnings)
    updates: dict[str, Any] = {}

    for field_name in _EXTRACTED_FIELDS:
        field_val: ExtractedValue | None = getattr(extraction, field_name)
        if field_val is None or field_val.value is None or not field_val.value.strip():
            continue

        evidence = field_val.evidence
        if evidence is None or evidence.page_number not in page_map:
            updates[field_name] = ExtractedValue(value=None, confidence=0.0, evidence=None)
            warnings.append(f"UNVERIFIED_EVIDENCE_{field_name.upper()}")
            continue

        norm_excerpt = _normalize_ws(evidence.excerpt)
        if not norm_excerpt or norm_excerpt not in page_map[evidence.page_number]:
            updates[field_name] = ExtractedValue(value=None, confidence=0.0, evidence=None)
            warnings.append(f"UNVERIFIED_EVIDENCE_{field_name.upper()}")

    if not updates:
        return extraction

    return extraction.model_copy(update={**updates, "warnings": warnings[:20]})


def build_user_prompt(page_text: PageAwareText, expected_type: DocumentType) -> str:
    """Construct delimited, injection-resistant user prompt for a single document."""
    delimited_pages = "\n\n".join(
        f"--- PAGE {page.page_number} START ---\n{page.text}\n--- PAGE {page.page_number} END ---"
        for page in page_text.pages
    )
    return (
        f"Expected upload slot (unverified hint only; classify independently): {expected_type.value}\n\n"
        f"{_SCHEMA_HINT}\n\n"
        f"Supplied document pages:\n{delimited_pages}"
    )


def create_openrouter_client(
    api_key: str,
    base_url: str = "https://openrouter.ai/api/v1",
    timeout_seconds: int = 30,
) -> OpenAI:
    """Create an OpenAI-compatible client configured for OpenRouter."""
    return OpenAI(
        api_key=api_key,
        base_url=base_url,
        timeout=float(timeout_seconds),
    )


def _strip_code_fences(raw_text: str) -> str:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def extract_document_fields(
    page_text: PageAwareText,
    expected_type: DocumentType,
    client: OpenAI,
    model: str,
    prompt_path: Path = DEFAULT_PROMPT_PATH,
    max_attempts: int = 2,
    max_tokens: int = 1024,
) -> DocumentExtraction:
    """Classify and extract structured fields from bounded PDF text with 1 bounded retry."""
    logger = get_logger("extraction")

    if not page_text.usable or not page_text.pages:
        return DocumentExtraction(
            document_id=page_text.document_id,
            classified_type="UNKNOWN",
            classification_confidence=0.0,
            warnings=list(page_text.warnings) or ["DOC_TEXT_UNREADABLE"],
        )

    system_prompt = prompt_path.read_text(encoding="utf-8")
    user_prompt = build_user_prompt(page_text, expected_type)
    last_error_code = "LLM_UNKNOWN_ERROR"

    for attempt in range(1, max_attempts + 1):
        try:
            response = client.chat.completions.create(
                model=model,
                temperature=0.0,
                max_tokens=max_tokens,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            )
            content = response.choices[0].message.content if response.choices else None
            if not content:
                raise ValueError("Empty LLM response content")

            payload = json.loads(_strip_code_fences(content))
            if not isinstance(payload, dict):
                raise TypeError("LLM response JSON is not an object")

            payload.setdefault("document_id", str(page_text.document_id))
            payload["document_id"] = str(page_text.document_id)

            parsed = DocumentExtraction.model_validate(payload)
            return verify_extraction_evidence(parsed, page_text)

        except (APITimeoutError, APIConnectionError, RateLimitError, InternalServerError) as exc:
            last_error_code = f"LLM_TRANSIENT_{type(exc).__name__}"
            logger.warning(
                "Transient OpenRouter error during extraction",
                extra={"context": {"attempt": attempt, "error_code": last_error_code, "model": model}},
            )
        except (json.JSONDecodeError, ValidationError, ValueError, TypeError) as exc:
            last_error_code = f"LLM_INVALID_OUTPUT_{type(exc).__name__}"
            logger.warning(
                "Invalid OpenRouter structured output",
                extra={"context": {"attempt": attempt, "error_code": last_error_code, "model": model}},
            )
        except APIError as exc:
            status_code = getattr(exc, "status_code", None)
            suffix = f"_{status_code}" if status_code else ""
            last_error_code = f"LLM_ERROR_{type(exc).__name__}{suffix}"
            logger.error(
                "OpenRouter API error during extraction",
                extra={"context": {"attempt": attempt, "error_code": last_error_code, "model": model}},
            )
            break

        if attempt < max_attempts:
            time.sleep(0.5 * attempt)

    return DocumentExtraction(
        document_id=page_text.document_id,
        classified_type="UNKNOWN",
        classification_confidence=0.0,
        warnings=[f"LLM_EXTRACTION_FAILED:{last_error_code}"],
    )
