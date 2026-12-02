"""Vendor submission form, demo scenario loader, and live LangGraph execution."""

import hashlib
import json
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import streamlit as st
from pydantic import ValidationError

from src.database.repository import VendorRepository
from src.models.schemas import DocumentType, UploadedDocument, VendorSubmissionInput
from src.models.state import VendorOnboardingState
from src.services.extraction import create_openrouter_client
from src.settings import PolicyConfig, Settings
from src.ui.styles import navigate_to, render_decision_banner
from src.workflow.graph import build_workflow
from src.workflow.nodes import WorkflowDependencies

FIXTURES_DIR = Path(__file__).resolve().parent.parent.parent / "tests" / "fixtures"
SCENARIOS_PATH = FIXTURES_DIR / "submissions.json"

_STAGE_LABELS: dict[str, str] = {
    "initialize_run": "1. Initialize run & persist submission",
    "validate_submission": "2. Validate form fields & uploaded PDFs",
    "extract_pdf_text": "3. Extract page-aware PDF text (PyMuPDF)",
    "classify_and_extract_documents": "4. Classify & extract structured fields (OpenRouter)",
    "cross_verify": "5. Cross-verify form vs. document evidence",
    "screen_internal_data": "6. Screen internal blocklist & duplicate/shared accounts",
    "decide": "7. Apply deterministic decision policy",
    "register_vendor": "8. Register approved internal vendor",
    "prepare_correction": "8. Prepare correction request",
    "prepare_rejection": "8. Prepare policy rejection",
    "deliver_notification": "9. Deliver in-app vendor notification",
    "finalize_run": "10. Finalize audit trail",
}


def _load_demo_scenarios() -> dict[str, dict]:
    if not SCENARIOS_PATH.exists():
        return {}
    return json.loads(SCENARIOS_PATH.read_text(encoding="utf-8"))


def _build_uploaded_doc(
    expected_type: DocumentType,
    filename: str,
    raw_bytes: bytes,
) -> UploadedDocument:
    tmp_dir = Path(tempfile.gettempdir()) / "vendorguard_uploads"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    doc_id = uuid4()
    tmp_path = tmp_dir / f"{doc_id}_{filename}"
    tmp_path.write_bytes(raw_bytes)
    return UploadedDocument(
        document_id=doc_id,
        expected_type=expected_type,
        original_filename=filename,
        mime_type="application/pdf",
        byte_size=len(raw_bytes),
        sha256=hashlib.sha256(raw_bytes).hexdigest(),
        storage_path=str(tmp_path),
        page_count=0,
    )


def _get_llm_client(settings: Settings):
    if settings.openrouter_api_key is None:
        return None
    key = settings.openrouter_api_key.get_secret_value().strip()
    if not key or key == "your_openrouter_api_key_here":
        return None
    return create_openrouter_client(
        api_key=key,
        base_url=settings.openrouter_base_url,
        timeout_seconds=settings.llm_timeout_seconds,
    )


def render_submit_page(
    repo: VendorRepository,
    policy: PolicyConfig,
    settings: Settings,
) -> None:
    """Render vendor onboarding submission form and live workflow execution."""
    st.title("New Vendor Onboarding")
    st.caption(
        "Submit Indian vendor KYC details and machine-readable PDFs for deterministic "
        "compliance verification."
    )

    llm_client = _get_llm_client(settings)
    if llm_client is None:
        st.warning(
            "OpenRouter API key is not configured. Submissions will still execute end-to-end, "
            "and document extraction checks will safely route to `PENDING`."
        )

    scenarios = _load_demo_scenarios()
    preset_docs: dict[str, Path] = {}

    if scenarios:
        col_demo, col_admin = st.columns([3, 2])
        with col_demo, st.expander("Demo Scenario Loader (Synthetic Fixtures)", expanded=False):
            options = ["(Manual Entry)"] + list(scenarios.keys())
            selected = st.selectbox(
                "Select a synthetic scenario",
                options=options,
                format_func=lambda k: scenarios[k]["label"] if k in scenarios else k,
            )
            if selected != "(Manual Entry)" and st.button(
                "Apply Scenario to Form", use_container_width=True
            ):
                st.session_state["demo_scenario"] = selected
                st.rerun()
        with col_admin, st.expander("Demo Controls", expanded=False):
            st.caption("Clear prior runs and registered test vendors (keeps blocklist).")
            if st.button("Reset Demo Data", use_container_width=True):
                repo.clear_demo_history()
                st.session_state.pop("selected_run_id", None)
                st.session_state.pop("last_run_summary", None)
                st.success("Demo history cleared.")

    active_key = st.session_state.get("demo_scenario")
    field_prefix = active_key or "manual"
    defaults: dict = {}
    if active_key and active_key in scenarios:
        defaults = scenarios[active_key]["input"]
        for slot, rel in scenarios[active_key]["documents"].items():
            p = FIXTURES_DIR / rel.replace("\\", "/")
            if p.exists():
                preset_docs[slot] = p
            else:
                st.warning(f"Fixture PDF not found for `{slot}`: `{p}`")
        st.info(f"Active Scenario Loaded: **{scenarios[active_key]['label']}**")

    with st.form("vendor_submission_form"):
        st.markdown('<div class="vg-section-title">1. Vendor Identity</div>', unsafe_allow_html=True)
        st.caption("Primary legal entity name and authorized point of contact.")
        c1, c2 = st.columns(2)
        with c1:
            legal_name = st.text_input(
                "Legal Name *",
                value=defaults.get("legal_name", ""),
                key=f"legal_name_{field_prefix}",
            )
            contact_email = st.text_input(
                "Contact Email *",
                value=defaults.get("contact_email", ""),
                key=f"contact_email_{field_prefix}",
            )
        with c2:
            contact_name = st.text_input(
                "Contact Name *",
                value=defaults.get("contact_name", ""),
                key=f"contact_name_{field_prefix}",
            )
            contact_phone = st.text_input(
                "Contact Phone (India) *",
                value=defaults.get("contact_phone", ""),
                key=f"contact_phone_{field_prefix}",
            )

        st.divider()
        st.markdown(
            '<div class="vg-section-title">2. Tax & Regulatory Identifiers</div>',
            unsafe_allow_html=True,
        )
        st.caption("15-character GSTIN and 10-character PAN (cross-checked for structural linkage).")
        t1, t2 = st.columns(2)
        with t1:
            gstin = st.text_input(
                "GSTIN (15 chars) *",
                value=defaults.get("gstin", ""),
                key=f"gstin_{field_prefix}",
            )
        with t2:
            pan = st.text_input(
                "PAN (10 chars) *",
                value=defaults.get("pan", ""),
                key=f"pan_{field_prefix}",
            )

        st.divider()
        st.markdown('<div class="vg-section-title">3. Banking Details</div>', unsafe_allow_html=True)
        st.caption("Account numbers are fingerprinted (SHA-256) and masked in all reports and logs.")
        b1, b2, b3 = st.columns(3)
        with b1:
            bank_holder = st.text_input(
                "Account Holder Name *",
                value=defaults.get("bank_account_holder_name", ""),
                key=f"bank_holder_{field_prefix}",
            )
        with b2:
            bank_acct = st.text_input(
                "Account Number *",
                value=defaults.get("bank_account_number", ""),
                type="password",
                key=f"bank_acct_{field_prefix}",
            )
        with b3:
            ifsc = st.text_input(
                "IFSC Code *",
                value=defaults.get("ifsc", ""),
                key=f"ifsc_{field_prefix}",
            )

        st.divider()
        st.markdown(
            '<div class="vg-section-title">4. Mandatory Supporting Documents (PDF)</div>',
            unsafe_allow_html=True,
        )
        st.caption("Machine-readable PDFs only (max 5 MB, 20 pages each).")
        up1, up2, up3 = st.columns(3)
        with up1:
            gst_file = st.file_uploader("GST Certificate", type=["pdf"], key="up_gst")
            if gst_file is None and "GST_CERTIFICATE" in preset_docs:
                st.caption(f"Preset: `{preset_docs['GST_CERTIFICATE'].name}`")
        with up2:
            pan_file = st.file_uploader("PAN Document", type=["pdf"], key="up_pan")
            if pan_file is None and "PAN_DOCUMENT" in preset_docs:
                st.caption(f"Preset: `{preset_docs['PAN_DOCUMENT'].name}`")
        with up3:
            bank_file = st.file_uploader("Bank Ownership Proof", type=["pdf"], key="up_bank")
            if bank_file is None and "BANK_PROOF" in preset_docs:
                st.caption(f"Preset: `{preset_docs['BANK_PROOF'].name}`")

        submitted = st.form_submit_button(
            "Run Onboarding Verification",
            type="primary",
            use_container_width=True,
        )

    if submitted:
        try:
            submission_input = VendorSubmissionInput(
                country="IN",
                legal_name=legal_name,
                contact_name=contact_name,
                contact_email=contact_email,
                contact_phone=contact_phone,
                gstin=gstin,
                pan=pan,
                bank_account_holder_name=bank_holder,
                bank_account_number=bank_acct,
                ifsc=ifsc,
            )
        except ValidationError as exc:
            st.error(f"Invalid form input: {exc}")
            return

        docs: list[UploadedDocument] = []
        for doc_type, uploaded in (
            (DocumentType.GST_CERTIFICATE, gst_file),
            (DocumentType.PAN_DOCUMENT, pan_file),
            (DocumentType.BANK_PROOF, bank_file),
        ):
            if uploaded is not None:
                docs.append(_build_uploaded_doc(doc_type, uploaded.name, uploaded.getvalue()))
            elif doc_type.value in preset_docs:
                p = preset_docs[doc_type.value]
                docs.append(_build_uploaded_doc(doc_type, p.name, p.read_bytes()))

        run_id = uuid4()
        submission_id = uuid4()
        deps = WorkflowDependencies(
            repo=repo,
            policy=policy,
            settings=settings,
            llm_client=llm_client,
        )
        compiled = build_workflow(deps)
        initial_state: VendorOnboardingState = {
            "run_id": run_id,
            "submission_id": submission_id,
            "correlation_id": str(run_id),
            "input": submission_input,
            "documents": docs,
            "validation_issues": [],
            "pdf_texts": {},
            "extractions": [],
            "check_results": [],
            "screening_results": [],
            "decision": None,
            "vendor_id": None,
            "notification_ids": [],
            "warnings": [],
            "technical_errors": [],
            "started_at": datetime.now(UTC),
            "completed_at": None,
        }

        with st.status("Executing LangGraph onboarding workflow...", expanded=True) as status_box:
            for update in compiled.stream(initial_state, stream_mode="updates"):
                for node_name, node_payload in update.items():
                    label = _STAGE_LABELS.get(node_name, node_name)
                    st.write(f"✓ {label}")
                    if isinstance(node_payload, dict) and node_name == "classify_and_extract_documents":
                        for ext in node_payload.get("extractions", []):
                            for warn in getattr(ext, "warnings", []):
                                if warn.startswith("LLM_"):
                                    st.warning(f"Extraction diagnostic: `{warn}`")
            status_box.update(label="Workflow execution completed", state="complete", expanded=True)

        run_uuid = UUID(str(run_id))
        run_row = repo.get_run(run_uuid)
        decision_row = repo.get_decision(run_uuid)
        decision_val = str(run_row.get("decision") or "PENDING") if run_row else "PENDING"
        summary_val = str(run_row.get("decision_summary") or "") if run_row else ""
        reason_codes = list(decision_row.get("reason_codes") or []) if decision_row else []

        st.session_state["selected_run_id"] = str(run_id)
        st.session_state["last_run_summary"] = {
            "run_id": str(run_id),
            "legal_name": submission_input.legal_name,
            "decision": decision_val,
            "summary": summary_val,
            "reason_codes": reason_codes,
        }

    last_run = st.session_state.get("last_run_summary")
    if isinstance(last_run, dict) and last_run.get("run_id"):
        render_decision_banner(
            decision=str(last_run["decision"]),
            title=f"Onboarding Result — {last_run['legal_name']}",
            subtitle=f"Run ID: {last_run['run_id']}",
            summary=str(last_run.get("summary") or "Workflow completed. Inspect the Verification Report for full evidence."),
        )
        if last_run.get("decision") == "PENDING" and "DUPLICATE_SCREEN" in (last_run.get("reason_codes") or []):
            st.info(
                "**Duplicate / Shared Account Detected:** This vendor GSTIN, PAN, or bank account was "
                "already registered in an earlier run. Click **Open Verification Report →** to review, "
                "or use **Reset Demo Data** in **Demo Controls** before re-running approval scenarios."
            )

        st.button(
            "Open Verification Report →",
            key="btn_open_report_submit",
            type="primary",
            on_click=navigate_to,
            args=("Verification Report", str(last_run["run_id"])),
        )
