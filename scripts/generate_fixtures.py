"""Generate synthetic machine-readable PDF fixtures and scenario JSON for testing/demo."""

import json
from pathlib import Path

import pymupdf

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
DOCS_DIR = FIXTURES_DIR / "documents"


def _write_text_pdf(path: Path, title: str, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open()
    page = doc.new_page()
    y = 60
    page.insert_text((50, y), "SYNTHETIC — FOR DEMONSTRATION ONLY", fontsize=10)
    y += 28
    page.insert_text((50, y), title, fontsize=14)
    y += 28
    for line in lines:
        page.insert_text((50, y), line, fontsize=11)
        y += 20
    doc.save(path)
    doc.close()


def _write_blank_pdf(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open()
    doc.new_page()  # No text layer (simulates scanned/unreadable PDF)
    doc.save(path)
    doc.close()


def generate_all() -> None:
    DOCS_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Happy Path (Acme Tech Pvt. Ltd.)
    _write_text_pdf(
        DOCS_DIR / "happy_gst.pdf",
        "FORM GST REG-06 — REGISTRATION CERTIFICATE",
        [
            "Registration Number (GSTIN): 27ABCDE1234F1Z5",
            "Legal Name: ACME TECH PRIVATE LIMITED",
            "Trade Name: Acme Tech",
            "Constitution of Business: Private Limited Company",
            "Date of Liability: 01/04/2023",
        ],
    )
    _write_text_pdf(
        DOCS_DIR / "happy_pan.pdf",
        "INCOME TAX DEPARTMENT — PERMANENT ACCOUNT NUMBER CARD",
        [
            "Permanent Account Number (PAN): ABCDE1234F",
            "Name: ACME TECH PRIVATE LIMITED",
            "Date of Incorporation: 15/01/2021",
        ],
    )
    _write_text_pdf(
        DOCS_DIR / "happy_bank.pdf",
        "BANK ACCOUNT OWNERSHIP & CANCELLED CHEQUE CERTIFICATE",
        [
            "Bank Name: HDFC Bank Ltd.",
            "Account Holder Name: ACME TECH PRIVATE LIMITED",
            "Account Number: 123456789012",
            "IFSC Code: HDFC0001234",
            "Account Type: Current Account",
        ],
    )

    # 2. Abbreviation Match (Bharat Logistics Pvt. Ltd. vs BHARAT LOGISTICS PRIVATE LIMITED)
    _write_text_pdf(
        DOCS_DIR / "abbrev_gst.pdf",
        "FORM GST REG-06 — REGISTRATION CERTIFICATE",
        [
            "GSTIN: 29KLMNO5678P1Z2",
            "Legal Name: BHARAT LOGISTICS PRIVATE LIMITED",
        ],
    )
    _write_text_pdf(
        DOCS_DIR / "abbrev_pan.pdf",
        "INCOME TAX DEPARTMENT — PAN RECORD",
        [
            "PAN: KLMNO5678P",
            "Name: BHARAT LOGISTICS PRIVATE LIMITED",
        ],
    )
    _write_text_pdf(
        DOCS_DIR / "abbrev_bank.pdf",
        "BANK ACCOUNT STATEMENT HEADER",
        [
            "Account Holder Name: BHARAT LOGISTICS PRIVATE LIMITED",
            "Account Number: 998877665544",
            "IFSC: ICIC0004321",
        ],
    )

    # 3. Bank Ownership Mismatch
    _write_text_pdf(
        DOCS_DIR / "mismatch_bank.pdf",
        "BANK ACCOUNT OWNERSHIP CERTIFICATE",
        [
            "Account Holder Name: UNRELATED HOLDINGS LLP",
            "Account Number: 123456789012",
            "IFSC: HDFC0001234",
        ],
    )

    # 4. Blocklisted Entity (matches config/blocklist.yml PAN ZZZZZ9999Z)
    _write_text_pdf(
        DOCS_DIR / "blocklist_gst.pdf",
        "FORM GST REG-06 — REGISTRATION CERTIFICATE",
        [
            "GSTIN: 27ZZZZZ9999Z1Z5",
            "Legal Name: ZENITH SHELL TRADERS PRIVATE LIMITED",
        ],
    )
    _write_text_pdf(
        DOCS_DIR / "blocklist_pan.pdf",
        "INCOME TAX DEPARTMENT — PAN RECORD",
        [
            "PAN: ZZZZZ9999Z",
            "Name: ZENITH SHELL TRADERS PRIVATE LIMITED",
        ],
    )
    _write_text_pdf(
        DOCS_DIR / "blocklist_bank.pdf",
        "BANK ACCOUNT OWNERSHIP CERTIFICATE",
        [
            "Account Holder Name: ZENITH SHELL TRADERS PRIVATE LIMITED",
            "Account Number: 554433221100",
            "IFSC: SBIN0005678",
        ],
    )

    # 5. Unreadable / Scanned PDF (no text layer)
    _write_blank_pdf(DOCS_DIR / "unreadable_blank.pdf")

    scenarios = {
        "happy_path": {
            "label": "Happy Path (APPROVED)",
            "input": {
                "country": "IN",
                "legal_name": "Acme Tech Private Limited",
                "contact_name": "Asha Rao",
                "contact_email": "asha@acmetech.example",
                "contact_phone": "+91 9876543210",
                "gstin": "27ABCDE1234F1Z5",
                "pan": "ABCDE1234F",
                "bank_account_holder_name": "Acme Tech Private Limited",
                "bank_account_number": "123456789012",
                "ifsc": "HDFC0001234",
            },
            "documents": {
                "GST_CERTIFICATE": "documents/happy_gst.pdf",
                "PAN_DOCUMENT": "documents/happy_pan.pdf",
                "BANK_PROOF": "documents/happy_bank.pdf",
            },
        },
        "abbreviation_match": {
            "label": "Legitimate Abbreviation (APPROVED)",
            "input": {
                "country": "IN",
                "legal_name": "Bharat Logistics Pvt. Ltd.",
                "contact_name": "Rohan Mehta",
                "contact_email": "rohan@bharatlog.example",
                "contact_phone": "9811122233",
                "gstin": "29KLMNO5678P1Z2",
                "pan": "KLMNO5678P",
                "bank_account_holder_name": "Bharat Logistics Pvt. Ltd.",
                "bank_account_number": "998877665544",
                "ifsc": "ICIC0004321",
            },
            "documents": {
                "GST_CERTIFICATE": "documents/abbrev_gst.pdf",
                "PAN_DOCUMENT": "documents/abbrev_pan.pdf",
                "BANK_PROOF": "documents/abbrev_bank.pdf",
            },
        },
        "wrong_document": {
            "label": "Wrong Document in PAN Slot (PENDING)",
            "input": {
                "country": "IN",
                "legal_name": "Acme Tech Private Limited",
                "contact_name": "Asha Rao",
                "contact_email": "asha@acmetech.example",
                "contact_phone": "9876543210",
                "gstin": "27ABCDE1234F1Z5",
                "pan": "ABCDE1234F",
                "bank_account_holder_name": "Acme Tech Private Limited",
                "bank_account_number": "123456789012",
                "ifsc": "HDFC0001234",
            },
            "documents": {
                "GST_CERTIFICATE": "documents/happy_gst.pdf",
                "PAN_DOCUMENT": "documents/happy_bank.pdf",
                "BANK_PROOF": "documents/happy_bank.pdf",
            },
        },
        "bank_mismatch": {
            "label": "Bank Ownership Mismatch (PENDING)",
            "input": {
                "country": "IN",
                "legal_name": "Acme Tech Private Limited",
                "contact_name": "Asha Rao",
                "contact_email": "asha@acmetech.example",
                "contact_phone": "9876543210",
                "gstin": "27ABCDE1234F1Z5",
                "pan": "ABCDE1234F",
                "bank_account_holder_name": "Acme Tech Private Limited",
                "bank_account_number": "123456789012",
                "ifsc": "HDFC0001234",
            },
            "documents": {
                "GST_CERTIFICATE": "documents/happy_gst.pdf",
                "PAN_DOCUMENT": "documents/happy_pan.pdf",
                "BANK_PROOF": "documents/mismatch_bank.pdf",
            },
        },
        "blocklist_hit": {
            "label": "Verified Internal Blocklist (REJECTED)",
            "input": {
                "country": "IN",
                "legal_name": "Zenith Shell Traders Private Limited",
                "contact_name": "Vikram Sen",
                "contact_email": "vikram@zenith.example",
                "contact_phone": "9822233344",
                "gstin": "27ZZZZZ9999Z1Z5",
                "pan": "ZZZZZ9999Z",
                "bank_account_holder_name": "Zenith Shell Traders Private Limited",
                "bank_account_number": "554433221100",
                "ifsc": "SBIN0005678",
            },
            "documents": {
                "GST_CERTIFICATE": "documents/blocklist_gst.pdf",
                "PAN_DOCUMENT": "documents/blocklist_pan.pdf",
                "BANK_PROOF": "documents/blocklist_bank.pdf",
            },
        },
        "unreadable_pdf": {
            "label": "Unreadable / Scanned PDF (PENDING)",
            "input": {
                "country": "IN",
                "legal_name": "Acme Tech Private Limited",
                "contact_name": "Asha Rao",
                "contact_email": "asha@acmetech.example",
                "contact_phone": "9876543210",
                "gstin": "27ABCDE1234F1Z5",
                "pan": "ABCDE1234F",
                "bank_account_holder_name": "Acme Tech Private Limited",
                "bank_account_number": "123456789012",
                "ifsc": "HDFC0001234",
            },
            "documents": {
                "GST_CERTIFICATE": "documents/happy_gst.pdf",
                "PAN_DOCUMENT": "documents/unreadable_blank.pdf",
                "BANK_PROOF": "documents/happy_bank.pdf",
            },
        },
    }

    (FIXTURES_DIR / "submissions.json").write_text(
        json.dumps(scenarios, indent=2),
        encoding="utf-8",
    )


if __name__ == "__main__":
    generate_all()
    print(f"Generated synthetic fixtures in {FIXTURES_DIR}")
