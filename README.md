# VendorGuard AI — Automated Vendor Onboarding (PS-2)

VendorGuard AI is an automated, auditable vendor onboarding system built for the **Zamp AI Solutions Analyst Case Study (PS-2 · Operations — Vendor Onboarding)**. It accepts vendor form details and machine-readable PDFs, extracts structured fields with source evidence via OpenRouter, runs deterministic cross-verification and internal screening rules, and outputs an explainable `APPROVED`, `PENDING`, or `REJECTED` decision with an in-app vendor notification and PostgreSQL audit trail.

---

## 1. Architecture

The application enforces strict 4-layer separation:

1. **UI (`app.py`, `src/ui/`):** Streamlit multipage interface (`New Submission`, `Verification Report`, `Dashboard & History`, `Vendor Inbox`) with an enterprise fintech theme (`.streamlit/config.toml`, `src/ui/styles.py`, `src/ui/inbox.py`), callback-driven cross-page report navigation, Submitted vs. AI-Extracted comparison table, verbatim PDF evidence viewer, and single-run/demo-data reset controls. Zero business or decision logic.
2. **Orchestration (`src/workflow/`):** Single `LangGraph` `StateGraph` (`graph.py`) and thin node factories (`nodes.py`) that delegate to domain services and persist `run_events`.
3. **Domain Services (`src/services/`):**
   - `validation.py`: Aggregate (non-fail-fast) form, format, GSTIN–PAN link, and PDF file validation + normalization.
   - `document.py`: Bounded, page-aware PyMuPDF text extraction (`max_pdf_mb`, `max_pdf_pages`, `max_pdf_chars`).
   - `extraction.py`: OpenRouter LLM gateway for document classification & structured extraction (`extra="forbid"`), verbatim `page_number` + `excerpt` verification, 1 bounded retry, and safe `UNKNOWN` fallback.
   - `verification.py`: Deterministic cross-document checks and RapidFuzz `token_sort_ratio` name matching (`Pvt. Ltd.` ↔ `PRIVATE LIMITED`).
   - `screening.py`: Internal blocklist, duplicate GSTIN/PAN, and shared bank-account fingerprint checks.
   - `decision.py`: Versioned deterministic policy engine.
   - `notification.py`: Template-backed in-app Vendor Inbox delivery.
4. **Persistence (`src/database/`):** PostgreSQL via `psycopg` 3 + `psycopg_pool`, idempotent `schema.sql`, and parameterized SQL in `repository.py`.

---

## 2. Workflow & Decision Rules

### End-to-End Pipeline
`submit → validate → extract_pdf → classify_and_extract → cross_verify → screen_internal → decide → (register | prepare_correction | prepare_rejection) → deliver_notification → finalize`

- **LLM Boundary:** OpenRouter is used **only** for document classification and structured field extraction with verbatim `page_number` + `excerpt` evidence. It never performs regex checks, fuzzy scoring, screening, or approval decisions.
- **Deterministic Precedence:**
  1. **`REJECTED`:** Exact `PAN` or `GSTIN` match on the active internal blocklist (`BLOCKLIST_SCREEN`, `BLOCKING`).
  2. **`PENDING`:** Any missing/invalid field, unreadable/wrong PDF, low-confidence/unverified extraction, name/account/IFSC mismatch, duplicate vendor, shared bank account, or incomplete mandatory check (`INCOMPLETE_VERIFICATION` failsafe).
  3. **`APPROVED`:** Every mandatory check in `config/policy.yml` is `PASS` with no blocking or pending issues.

---

## 3. Local Setup & Running

### Prerequisites
- Python 3.11+
- PostgreSQL 17 (or Docker/managed PostgreSQL)

### Installation
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

### Configuration
1. Copy `.env.example` to `.env`:
   ```powershell
   Copy-Item .env.example .env
   ```
2. Set `DATABASE_URL` and `OPENROUTER_API_KEY` (plus `OPENROUTER_MODEL`, e.g., `google/gemini-2.5-flash`) in `.env`. Never commit `.env`.

### Database & Fixtures Initialization
```powershell
.\.venv\Scripts\python.exe scripts\init_db.py
.\.venv\Scripts\python.exe scripts\generate_fixtures.py
```

### Launch Streamlit UI
```powershell
.\.venv\Scripts\streamlit.exe run app.py
```

---

## 4. Streamlit Community Cloud Deployment (Optional)

1. Push the repository (excluding `.env`) to GitHub.
2. Provision a managed PostgreSQL database (e.g., Neon or Supabase) and configure `DATABASE_URL`, `OPENROUTER_API_KEY`, and `OPENROUTER_MODEL` in Streamlit Community Cloud **Secrets**.
3. Set the main file path to `app.py` (dependencies are declared in both `pyproject.toml` and `requirements.txt`).
4. `app.py` automatically applies `src/database/schema.sql` and seeds `config/blocklist.yml` idempotently on startup.

---

## 5. Testing

```powershell
.\.venv\Scripts\ruff.exe check app.py src tests scripts
.\.venv\Scripts\pytest.exe
```

- `test_live_openrouter_smoke_if_configured` in `tests/test_extraction.py` runs automatically when a valid `OPENROUTER_API_KEY` is set in `.env`.

---

## 6. Truthful Verification Boundary & Known Limitations

- **Scoped Country Assumption:** Vendor onboarding is scoped to Indian business entities (`country = "IN"`, GSTIN/PAN/IFSC).
- **Internal Checks Only:**
  - Format validation is **not** government GST/PAN verification.
  - Bank proof matching is **not** a bank penny-drop check.
  - Internal blocklist screening is **not** external sanctions screening.
- **No OCR:** Scanned/image-only PDFs return `DOC_TEXT_UNREADABLE` and route safely to `PENDING`.
- **In-App Inbox Only:** SMTP email delivery is out of scope for the one-day MVP; notifications persist to the Vendor Inbox in PostgreSQL.
- **Synchronous Execution:** Workflow runs execute synchronously in Streamlit and stream node updates live.

---

## 7. Demo Script (5-Minute Video & Live Interview)

Use the **Demo Scenario Loader** on the **New Submission** page:
1. **Happy Path (`APPROVED`):** Load *Happy Path (APPROVED)*, submit, show live LangGraph stages executing, inspect the **Verification Report** (masked identifiers, `100%` match, verbatim evidence, audit events), and show the **Vendor Inbox** notification.
2. **Legitimate Abbreviation (`APPROVED`):** Load *Legitimate Abbreviation (APPROVED)* (`Bharat Logistics Pvt. Ltd.` vs `BHARAT LOGISTICS PRIVATE LIMITED`) to demonstrate normalization + RapidFuzz matching.
3. **Wrong Document (`PENDING`):** Load *Wrong Document in PAN Slot (PENDING)* to show `DOC_TYPE_MATCH` failure and targeted corrective action.
4. **Verified Blocklist (`REJECTED`):** Load *Verified Internal Blocklist (REJECTED)* (`PAN: ZZZZZ9999Z`) to show deterministic `REJECTED` precedence.
5. **Dashboard & Persistence:** Open **Dashboard & History**, refresh the browser, and show that runs, decisions, and audit trails persist in PostgreSQL.
