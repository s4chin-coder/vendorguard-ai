"""Safe, page-aware PDF text extraction using PyMuPDF."""

import re
from pathlib import Path
from uuid import UUID

import pymupdf

from src.models.schemas import PageAwareText, PageText

_MULTISPACE_RE = re.compile(r"[ \t]+")


def _clean_page_text(raw: str) -> str:
    lines = [_MULTISPACE_RE.sub(" ", line).strip() for line in raw.splitlines()]
    return "\n".join(line for line in lines if line)


def extract_pdf_text(
    document_id: UUID,
    pdf_source: bytes | str | Path,
    max_pdf_mb: int = 5,
    max_pdf_pages: int = 20,
    max_pdf_chars: int = 40000,
) -> PageAwareText:
    """Extract bounded, page-delimited text from a machine-readable PDF.

    Unreadable, encrypted, oversized, or image-only PDFs return usable=False
    with safe diagnostic warnings instead of raising unhandled exceptions.
    """
    max_bytes = max_pdf_mb * 1024 * 1024
    try:
        if isinstance(pdf_source, (str, Path)):
            path = Path(pdf_source)
            if not path.exists():
                return PageAwareText(
                    document_id=document_id,
                    page_count=0,
                    total_chars=0,
                    usable=False,
                    warnings=["PDF_FILE_NOT_FOUND"],
                )
            pdf_bytes = path.read_bytes()
        else:
            pdf_bytes = pdf_source
    except OSError:
        return PageAwareText(
            document_id=document_id,
            page_count=0,
            total_chars=0,
            usable=False,
            warnings=["PDF_READ_ERROR"],
        )

    if not pdf_bytes or len(pdf_bytes) > max_bytes:
        return PageAwareText(
            document_id=document_id,
            page_count=0,
            total_chars=0,
            usable=False,
            warnings=["PDF_SIZE_INVALID"],
        )

    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except (pymupdf.FileDataError, RuntimeError, ValueError):
        return PageAwareText(
            document_id=document_id,
            page_count=0,
            total_chars=0,
            usable=False,
            warnings=["PDF_CORRUPT_OR_INVALID"],
        )

    try:
        if doc.is_encrypted:
            return PageAwareText(
                document_id=document_id,
                page_count=doc.page_count,
                total_chars=0,
                usable=False,
                warnings=["PDF_ENCRYPTED"],
            )

        page_count = doc.page_count
        if page_count == 0 or page_count > max_pdf_pages:
            return PageAwareText(
                document_id=document_id,
                page_count=page_count,
                total_chars=0,
                usable=False,
                warnings=["PDF_PAGE_LIMIT_EXCEEDED" if page_count > max_pdf_pages else "PDF_EMPTY"],
            )

        pages: list[PageText] = []
        warnings: list[str] = []
        total_chars = 0

        for idx in range(page_count):
            raw_text = doc.load_page(idx).get_text("text") or ""
            cleaned = _clean_page_text(raw_text)
            if not cleaned:
                continue

            remaining = max_pdf_chars - total_chars
            if remaining <= 0:
                warnings.append("PDF_CHAR_LIMIT_TRUNCATED")
                break
            if len(cleaned) > remaining:
                cleaned = cleaned[:remaining]
                warnings.append("PDF_CHAR_LIMIT_TRUNCATED")

            pages.append(PageText(page_number=idx + 1, text=cleaned))
            total_chars += len(cleaned)

        if total_chars == 0:
            return PageAwareText(
                document_id=document_id,
                page_count=page_count,
                total_chars=0,
                pages=[],
                usable=False,
                warnings=["DOC_TEXT_UNREADABLE"],
            )

        return PageAwareText(
            document_id=document_id,
            page_count=page_count,
            total_chars=total_chars,
            pages=pages,
            usable=True,
            warnings=warnings,
        )
    finally:
        doc.close()
