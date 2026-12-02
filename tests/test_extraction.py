"""Phase 3 tests: PyMuPDF extraction, OpenRouter contract, evidence check, and live smoke."""

import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import httpx
import pytest
from dotenv import load_dotenv
from openai import APITimeoutError

from src.models.schemas import DocumentType
from src.services.document import extract_pdf_text
from src.services.extraction import (
    create_openrouter_client,
    extract_document_fields,
)

FIXTURES_DOCS = Path(__file__).resolve().parent / "fixtures" / "documents"


def _mock_client_with_contents(contents: list[str | Exception]) -> MagicMock:
    client = MagicMock()
    side_effects = []
    for item in contents:
        if isinstance(item, Exception):
            side_effects.append(item)
        else:
            msg = SimpleNamespace(content=item)
            choice = SimpleNamespace(message=msg)
            side_effects.append(SimpleNamespace(choices=[choice]))
    client.chat.completions.create.side_effect = side_effects
    return client


def test_pymupdf_extracts_synthetic_gst_pdf() -> None:
    doc_id = uuid4()
    result = extract_pdf_text(doc_id, FIXTURES_DOCS / "happy_gst.pdf")
    assert result.usable is True
    assert result.page_count == 1
    assert "27ABCDE1234F1Z5" in result.pages[0].text
    assert "ACME TECH PRIVATE LIMITED" in result.pages[0].text


def test_pymupdf_handles_blank_and_corrupt_pdfs_safely() -> None:
    blank = extract_pdf_text(uuid4(), FIXTURES_DOCS / "unreadable_blank.pdf")
    assert blank.usable is False
    assert "DOC_TEXT_UNREADABLE" in blank.warnings

    corrupt = extract_pdf_text(uuid4(), b"not-a-pdf")
    assert corrupt.usable is False
    assert "PDF_CORRUPT_OR_INVALID" in corrupt.warnings


def test_unreadable_pdf_skips_llm_and_returns_unknown() -> None:
    blank = extract_pdf_text(uuid4(), FIXTURES_DOCS / "unreadable_blank.pdf")
    client = MagicMock()
    ext = extract_document_fields(blank, DocumentType.PAN_DOCUMENT, client, "test-model")
    assert ext.classified_type == "UNKNOWN"
    assert ext.pan is None
    client.chat.completions.create.assert_not_called()


def test_extraction_validates_schema_and_verifies_evidence() -> None:
    page_text = extract_pdf_text(uuid4(), FIXTURES_DOCS / "happy_gst.pdf")
    payload = {
        "classified_type": "GST_CERTIFICATE",
        "classification_confidence": 0.96,
        "legal_name": {
            "value": "ACME TECH PRIVATE LIMITED",
            "confidence": 0.95,
            "evidence": {
                "page_number": 1,
                "excerpt": "Legal Name: ACME TECH PRIVATE LIMITED",
            },
        },
        "gstin": {
            "value": "27ABCDE1234F1Z5",
            "confidence": 0.98,
            "evidence": {
                "page_number": 1,
                "excerpt": "Registration Number (GSTIN): 27ABCDE1234F1Z5",
            },
        },
        "pan": None,
        "account_holder_name": None,
        "account_number": None,
        "ifsc": None,
        "warnings": [],
    }
    client = _mock_client_with_contents([json.dumps(payload)])
    ext = extract_document_fields(page_text, DocumentType.GST_CERTIFICATE, client, "test-model")

    assert ext.classified_type == DocumentType.GST_CERTIFICATE
    assert ext.gstin is not None and ext.gstin.value == "27ABCDE1234F1Z5"
    assert ext.pan is None


def test_extraction_nullifies_field_with_unverified_evidence() -> None:
    page_text = extract_pdf_text(uuid4(), FIXTURES_DOCS / "happy_gst.pdf")
    payload = {
        "classified_type": "GST_CERTIFICATE",
        "classification_confidence": 0.95,
        "legal_name": {
            "value": "FABRICATED COMPANY",
            "confidence": 0.99,
            "evidence": {
                "page_number": 1,
                "excerpt": "THIS TEXT DOES NOT EXIST IN PDF",
            },
        },
        "gstin": {
            "value": "27ABCDE1234F1Z5",
            "confidence": 0.98,
            "evidence": {
                "page_number": 99,  # non-existent page
                "excerpt": "27ABCDE1234F1Z5",
            },
        },
        "warnings": [],
    }
    client = _mock_client_with_contents([json.dumps(payload)])
    ext = extract_document_fields(page_text, DocumentType.GST_CERTIFICATE, client, "test-model")

    assert ext.legal_name is not None and ext.legal_name.value is None
    assert ext.gstin is not None and ext.gstin.value is None
    assert "UNVERIFIED_EVIDENCE_LEGAL_NAME" in ext.warnings
    assert "UNVERIFIED_EVIDENCE_GSTIN" in ext.warnings


def test_extraction_retries_once_on_invalid_json_and_falls_back_on_timeout() -> None:
    page_text = extract_pdf_text(uuid4(), FIXTURES_DOCS / "happy_gst.pdf")

    valid_payload = json.dumps(
        {
            "classified_type": "GST_CERTIFICATE",
            "classification_confidence": 0.90,
            "warnings": [],
        }
    )
    client_retry = _mock_client_with_contents(["{not-json", valid_payload])
    ext_ok = extract_document_fields(
        page_text, DocumentType.GST_CERTIFICATE, client_retry, "test-model", max_attempts=2
    )
    assert ext_ok.classified_type == DocumentType.GST_CERTIFICATE
    assert client_retry.chat.completions.create.call_count == 2

    req = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
    timeout_err = APITimeoutError(request=req)
    client_fail = _mock_client_with_contents([timeout_err, timeout_err])
    ext_fail = extract_document_fields(
        page_text, DocumentType.GST_CERTIFICATE, client_fail, "test-model", max_attempts=2
    )
    assert ext_fail.classified_type == "UNKNOWN"
    assert ext_fail.gstin is None
    assert any(w.startswith("LLM_EXTRACTION_FAILED:") for w in ext_fail.warnings)


def test_live_openrouter_smoke_if_configured() -> None:
    load_dotenv()
    api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not api_key or api_key == "your_openrouter_api_key_here":
        pytest.skip("OPENROUTER_API_KEY not configured; skipping live OpenRouter smoke test")

    model = os.getenv("OPENROUTER_MODEL", "google/gemini-2.5-flash-lite")
    base_url = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
    max_tokens = int(os.getenv("OPENROUTER_MAX_TOKENS", "1024"))
    client = create_openrouter_client(api_key=api_key, base_url=base_url, timeout_seconds=30)

    page_text = extract_pdf_text(uuid4(), FIXTURES_DOCS / "happy_gst.pdf")
    ext = extract_document_fields(
        page_text,
        DocumentType.GST_CERTIFICATE,
        client,
        model,
        max_tokens=max_tokens,
    )
    assert ext.classified_type == DocumentType.GST_CERTIFICATE
    assert ext.gstin is not None and ext.gstin.value == "27ABCDE1234F1Z5"
    assert ext.gstin.evidence is not None
