# PROGRESS.md — VendorGuard AI Implementation Tracker

**Target:** Zamp AI Solutions Analyst Case Study — PS-2 (Vendor Onboarding)  
**Plan:** [PLAN.md](PLAN.md) | **Brief:** [CASE_STUDY.pdf.pdf](CASE_STUDY.pdf.pdf) | **Rules:** [AGENTS.md](AGENTS.md)

---

## Completed Phases

- [x] **Phase 0 — Confirm rubric & freeze scope**
  - Reconciled [CASE_STUDY.pdf.pdf](CASE_STUDY.pdf.pdf) PS-2 and submission requirements against [PLAN.md](PLAN.md).
  - Froze one-day MVP scope (`country = "IN"` assumption, in-app Vendor Inbox, local Postgres first, no SMTP/LangSmith/OCR).
  - Created [AGENTS.md](AGENTS.md) and [PROGRESS.md](PROGRESS.md).
- [x] **Phase 1 — Project skeleton, config & database**
  - Added `pyproject.toml`, `.env.example`, `.gitignore`, `.streamlit/config.toml`, `config/policy.yml`, `config/blocklist.yml`.
  - Implemented `src/settings.py`, `src/models/schemas.py`, `src/models/state.py`, and `src/utils/logger.py` (JSON masking formatter + PAN/GSTIN/account/email/phone redaction).
  - Implemented `src/database/schema.sql`, `src/database/connection.py` (`psycopg_pool`), `src/database/repository.py`, and `scripts/init_db.py`.
  - Installed dependencies in `.venv` and verified `ruff check` + `tests/test_phase1_foundation.py`.
  - Installed PostgreSQL 17 (`vendorguard` database), configured `.env` (excluded via `.gitignore`), ran `scripts/init_db.py` (schema applied + 3 blocklist entries seeded), and verified live DB roundtrip tests.

- [x] **Phase 2 — Deterministic domain core**
  - Implemented `src/services/validation.py` (aggregate form/identifier/PDF validation and normalization).
  - Implemented `src/services/verification.py` (cross-document checks, RapidFuzz name matching, masked evidence).
  - Implemented `src/services/screening.py` (internal blocklist identifier/name review, duplicate GSTIN/PAN, shared bank account).
  - Implemented `src/services/decision.py` (`REJECTED > PENDING > APPROVED` precedence + mandatory-check failsafe).
  - Added and passed unit tests in `tests/test_validation.py`, `tests/test_verification.py`, and `tests/test_decision.py`.

- [x] **Phase 3 — PDF & LLM extraction vertical slice**
  - Implemented `src/services/document.py` (safe, bounded, page-aware PyMuPDF extraction; isolates unreadable/corrupt/encrypted PDFs).
  - Implemented `src/prompts/document_extract.txt` and `src/services/extraction.py` (OpenRouter gateway, Pydantic `extra="forbid"` validation, verbatim page+excerpt verification, 1 bounded retry, controlled `UNKNOWN` fallback).
  - Created `scripts/generate_fixtures.py` and generated synthetic PDF fixtures (`tests/fixtures/documents/*.pdf` and `tests/fixtures/submissions.json`).
  - Added and ran `tests/test_extraction.py` (6 passed, 1 live smoke skipped because `OPENROUTER_API_KEY` is still placeholder).

- [x] **Phase 4 — Happy-path LangGraph & persistence**
  - Implemented `src/services/notification.py` (deterministic template-backed in-app inbox notifications).
  - Implemented `src/workflow/nodes.py` (thin node factories + `WorkflowDependencies`) and `src/workflow/graph.py` (`StateGraph`, conditional routing, `run_onboarding`).
  - Added `get_check_results` and `get_decision` read helpers to `src/database/repository.py`.
  - Added and passed `tests/test_workflow.py` against real PostgreSQL 17 and synthetic PDFs (happy path `APPROVED`, wrong document `PENDING`, bank mismatch `PENDING`, blocklist `REJECTED`, unreadable PDF `PENDING`).

- [x] **Phase 5 — Streamlit demonstration UI**
  - Implemented `app.py` (resource-cached pool/settings/policy, sidebar navigation, boundary notices).
  - Implemented `src/ui/submit.py` (vendor form, 3 PDF slots, one-click Demo Scenario Loader, real LangGraph `stream(stream_mode="updates")` progress).
  - Implemented `src/ui/report.py` (decision summary, masked checks + evidence, internal vs external boundary, `run_events` timeline).
  - Implemented `src/ui/dashboard.py` (decision metrics, persistent run history, Vendor Notification Inbox).
  - Verified `tests/test_ui_smoke.py` (`AppTest` across all 4 pages) and live `streamlit run app.py` health probe.

- [x] **Phase 6 — Required edge cases & synthetic fixtures**
  - Added `tests/test_database.py` (schema health, blocklist, event sequencing, duplicate/shared-account queries).
  - Expanded `tests/test_workflow.py` to cover all 5 required scenarios (happy path `APPROVED`, abbreviation `APPROVED`, wrong doc `PENDING`, bank mismatch `PENDING`, blocklist `REJECTED`) plus missing docs, LLM failure, duplicate vendor/shared account, unreadable PDF, and sensitive-data masking.
  - Verified full `pytest` suite: **38 passed, 1 skipped** (`test_live_openrouter_smoke_if_configured` skipped until `OPENROUTER_API_KEY` is configured).

- [x] **Phase 7 — Local reliability pass & deployment prep**
  - Verified dependencies (`pyproject.toml` + `requirements.txt` for Streamlit Community Cloud) and secret scan (no hardcoded API keys or DB passwords; `.env` excluded in `.gitignore`).
  - Verified local PostgreSQL 17 (`scripts/init_db.py`), live Streamlit server health (`200 ok`), and `AppTest` smoke across all 4 pages.
  - Cloud deployment (Streamlit Community Cloud + managed Postgres) remains optional P1.
- [x] **Phase 8 — Submission polish & documentation**
  - Completed `README.md` with architecture, local/cloud setup, workflow, decision rules, truthful verification boundaries, limitations, and 5-minute demo script.
  - Ran final `ruff check` (0 errors) and `pytest` (**39 passed, 0 skipped** including live OpenRouter smoke test with `google/gemini-2.5-flash-lite`).
  - Verified all 6 demo scenarios end-to-end against live OpenRouter + PyMuPDF + PostgreSQL; fixed `session_state` widget key binding and added safe **Reset Demo Data** buttons in the UI.
  - Upgraded Streamlit UI to an enterprise fintech/compliance theme (`.streamlit/config.toml`, `src/ui/styles.py`, `src/ui/inbox.py`, 4-section submission form, grouped Verification Report with verbatim PDF evidence, KPI Dashboard with search/filters, and structured Inbox cards).
  - Manual user actions remaining: record the mandatory 5-minute demo video and verify the live Streamlit Community Cloud URL.

---

## Remaining Tasks

- [ ] *(Manual)* Record 5-minute max narrated demo video (no slides) using the Demo Scenario Loader
- [ ] *(Optional P1)* Deploy to Streamlit Community Cloud + managed PostgreSQL and submit links to hiring coordinator

---

## Test Results

| Suite / Check | Status | Notes |
|---|---|---|
| `pytest tests/test_phase1_foundation.py` | **6 passed** | Unit, schema, masking, and live PostgreSQL 17 roundtrip tests all passed |
| `scripts/init_db.py` | **Passed** | Applied `schema.sql` and seeded 3 blocklist entries into `vendorguard` |
| `ruff check src tests scripts` | **Passed** | 0 errors |
| `pytest tests/test_validation.py` | **5 passed** | Format, GSTIN–PAN link, normalization, aggregate errors |
| `pytest tests/test_verification.py` | **4 passed** | Name similarity boundaries, wrong doc slot, bank holder mismatch, masking |
| `pytest tests/test_decision.py` | **5 passed** | Precedence (`REJECTED > PENDING > APPROVED`), failsafe, screening |
| `pytest tests/test_extraction.py` | **7 passed** | PyMuPDF, evidence check, retry/timeout fallback, and live OpenRouter (`google/gemini-2.5-flash-lite`) passed |
| `pytest tests/test_ui_smoke.py` | **1 passed** | Streamlit `AppTest` across all 4 pages against PostgreSQL |
| `pytest tests/test_database.py` | **2 passed** | Schema health, blocklist query, run/event/check/decision/vendor queries |
| `pytest tests/test_workflow.py` | **9 passed** | All 5 required scenarios + missing docs, LLM failure, duplicate/shared account, unreadable PDF |
| Live UI E2E (Happy Path + Edge Cases) | Not run | Pending Phase 7 |

---

## Blockers & Open Decisions

- None. Local PostgreSQL 17 (`vendorguard`) and OpenRouter (`google/gemini-2.5-flash-lite`) are both verified and passing.
