"""Verification report page rendering persisted checks, evidence, and audit events."""

from uuid import UUID

import streamlit as st

from src.database.repository import VendorRepository
from src.ui.styles import navigate_to, render_decision_banner
from src.utils.logger import mask_gstin, mask_pan

_DOC_CHECKS = {"DOC_TYPE_MATCH", "MANDATORY_EVIDENCE"}
_SCREENING_CHECKS = {"BLOCKLIST_SCREEN", "DUPLICATE_SCREEN"}
_COMPARISON_FIELDS: list[tuple[str, str]] = [
    ("LEGAL_NAME_MATCH", "Legal Name"),
    ("PAN_DOC_MATCH", "PAN"),
    ("GST_DOC_MATCH", "GSTIN"),
    ("BANK_HOLDER_MATCH", "Bank Account Holder"),
    ("ACCOUNT_DOC_MATCH", "Account Number (Last 4)"),
    ("IFSC_DOC_MATCH", "IFSC Code"),
]


def _render_comparison_table(checks: list[dict]) -> None:
    st.subheader("Submitted vs. AI-Extracted Comparison")
    by_code = {c["check_code"]: c for c in checks}
    rows = []
    for code, label in _COMPARISON_FIELDS:
        item = by_code.get(code)
        if not item:
            continue
        rows.append(
            {
                "Field": label,
                "Submitted (Masked)": item.get("submitted_value_masked") or "—",
                "AI Extracted (Masked)": item.get("extracted_value_masked") or "—",
                "Similarity Score": (
                    f"{item['similarity_score']:.1f}%"
                    if item.get("similarity_score") is not None
                    else "Exact / N/A"
                ),
                "Match Status": item["status"],
            }
        )
    if rows:
        st.dataframe(rows, use_container_width=True, hide_index=True)
    else:
        st.caption("No cross-document field comparisons were recorded for this run.")


def _render_check_group(title: str, items: list[dict]) -> None:
    st.markdown(f'<div class="vg-section-title">{title}</div>', unsafe_allow_html=True)
    if not items:
        st.caption("No checks recorded in this category.")
        return

    rows = [
        {
            "Check": c["check_code"],
            "Status": c["status"],
            "Severity": c["severity"],
            "Submitted": c.get("submitted_value_masked") or "—",
            "AI Extracted": c.get("extracted_value_masked") or "—",
            "Similarity": f"{c['similarity_score']:.1f}%" if c.get("similarity_score") is not None else "—",
            "Message": c["message"],
        }
        for c in items
    ]
    st.dataframe(rows, use_container_width=True, hide_index=True)

    evidenced = [c for c in items if c.get("evidence_excerpt")]
    if evidenced:
        with st.expander(f"View Verbatim PDF Evidence ({len(evidenced)} items)", expanded=False):
            for c in evidenced:
                page = c.get("page_number") or "?"
                st.markdown(
                    f"- **{c['check_code']}** — Page {page}: `\"{c['evidence_excerpt']}\"`"
                )


def render_report_page(repo: VendorRepository) -> None:
    """Render detailed verification report and audit timeline from PostgreSQL."""
    st.title("Verification Report & Audit Trail")

    nav1, nav2, _ = st.columns([1.4, 1.4, 3])
    with nav1:
        st.button(
            "← Back to Dashboard & History",
            key="report_top_back_dash",
            on_click=navigate_to,
            args=("Dashboard & History",),
            use_container_width=True,
        )
    with nav2:
        st.button(
            "View Vendor Inbox →",
            key="report_top_inbox",
            on_click=navigate_to,
            args=("Vendor Inbox",),
            use_container_width=True,
        )

    runs = repo.list_runs(limit=50)
    if not runs:
        st.info("No workflow runs recorded yet. Submit a vendor on the New Submission page.")
        return

    run_ids = [str(r["id"]) for r in runs]
    default_id = st.session_state.get("selected_run_id")
    default_idx = run_ids.index(default_id) if default_id in run_ids else 0

    run_labels = {
        str(r["id"]): f"{r['legal_name']} — {r.get('decision') or r['status']} ({str(r['id'])[:8]})"
        for r in runs
    }
    chosen_id = st.selectbox(
        "Select Workflow Run",
        options=run_ids,
        index=default_idx,
        format_func=lambda rid: run_labels.get(rid, rid),
    )
    st.session_state["selected_run_id"] = chosen_id

    run_uuid = UUID(chosen_id)
    run_row = next((r for r in runs if str(r["id"]) == chosen_id), None)
    decision_row = repo.get_decision(run_uuid)
    checks = repo.get_check_results(run_uuid)
    events = repo.get_run_events(run_uuid)

    if run_row:
        decision_val = str(run_row.get("decision") or run_row["status"])
        started_str = run_row["started_at"].strftime("%Y-%m-%d %H:%M:%S UTC")
        summary_text = (
            decision_row["summary"]
            if decision_row
            else (run_row.get("decision_summary") or "Run in progress or incomplete.")
        )
        render_decision_banner(
            decision=decision_val,
            title=run_row["legal_name"],
            subtitle=f"Run ID: {chosen_id} · Started: {started_str}",
            summary=summary_text,
        )

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Decision", decision_val)
        m2.metric("Policy Version", f"v{run_row['policy_version']}")
        m3.metric("Extraction Model", run_row["llm_model"])
        m4.metric("Masked Tax IDs", f"{mask_gstin(run_row['gstin'])} / {mask_pan(run_row['pan'])}")

    if decision_row:
        reason_codes = decision_row.get("reason_codes") or []
        actions = decision_row.get("corrective_actions") or []
        if reason_codes:
            st.write("**Reason Codes:**", " ".join(f"`{code}`" for code in reason_codes))
        if actions:
            with st.container(border=True):
                st.markdown("**Required / Corrective Actions**")
                for action in actions:
                    st.write(f"- {action}")

    st.divider()
    _render_comparison_table(checks)

    st.divider()
    st.subheader("Verification & Screening Breakdown")

    doc_checks = [c for c in checks if c["check_code"] in _DOC_CHECKS]
    screening_checks = [c for c in checks if c["check_code"] in _SCREENING_CHECKS]
    cross_checks = [
        c for c in checks if c["check_code"] not in _DOC_CHECKS and c["check_code"] not in _SCREENING_CHECKS
    ]

    _render_check_group("Document Classification & Mandatory Evidence", doc_checks)
    _render_check_group("Cross-Document Consistency", cross_checks)
    _render_check_group("Internal Blocklist & Duplicate Screening", screening_checks)

    col_int, col_ext = st.columns(2)
    with col_int:
        st.info(
            "**Internal Consistency Checks Performed:** Format validation, GSTIN–PAN link, "
            "PyMuPDF/LLM evidence extraction, RapidFuzz name matching, internal blocklist, "
            "and duplicate/shared-account screening."
        )
    with col_ext:
        st.caption(
            "**External Verification Not Performed:** No government GST/PAN API lookup, "
            "no bank penny-drop, and no external sanctions screening."
        )

    st.subheader("Workflow Audit Trail")
    if events:
        event_rows = [
            {
                "Seq": e["sequence_no"],
                "Timestamp (UTC)": e["created_at"].strftime("%Y-%m-%d %H:%M:%S"),
                "Stage": e["stage"],
                "Event": e["event_type"],
                "Status": e["status"],
                "Details": str(e.get("safe_payload") or {}),
            }
            for e in events
        ]
        st.dataframe(event_rows, use_container_width=True, hide_index=True)

    b1, b2, _ = st.columns([1.4, 1.4, 3])
    with b1:
        st.button(
            "← Back to Dashboard & History",
            key="report_bot_back_dash",
            on_click=navigate_to,
            args=("Dashboard & History",),
            use_container_width=True,
        )
    with b2:
        st.button(
            "View Vendor Inbox →",
            key="report_bot_inbox",
            on_click=navigate_to,
            args=("Vendor Inbox",),
            use_container_width=True,
        )
