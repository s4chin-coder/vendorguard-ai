"""Verification report page rendering persisted checks, evidence, and audit events."""

from uuid import UUID

import streamlit as st

from src.database.repository import VendorRepository
from src.utils.logger import mask_gstin, mask_pan


def render_report_page(repo: VendorRepository) -> None:
    """Render detailed verification report and audit timeline from PostgreSQL."""
    st.header("Verification Report & Audit Trail")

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
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Decision", run_row.get("decision") or run_row["status"])
        c2.metric("Policy Version", run_row["policy_version"])
        c3.metric("Model", run_row["llm_model"])
        c4.metric("Masked GSTIN / PAN", f"{mask_gstin(run_row['gstin'])} / {mask_pan(run_row['pan'])}")

    if decision_row:
        dec = decision_row["decision"]
        if dec == "APPROVED":
            st.success(decision_row["summary"])
        elif dec == "REJECTED":
            st.error(decision_row["summary"])
        else:
            st.warning(decision_row["summary"])

        reason_codes = decision_row.get("reason_codes") or []
        actions = decision_row.get("corrective_actions") or []
        if reason_codes:
            st.write("**Reason Codes:**", ", ".join(f"`{code}`" for code in reason_codes))
        if actions:
            st.subheader("Required / Corrective Actions")
            for action in actions:
                st.write(f"- {action}")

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

    st.subheader("Verification & Screening Checks")
    if checks:
        table_rows = [
            {
                "Check": c["check_code"],
                "Status": c["status"],
                "Severity": c["severity"],
                "Submitted (Masked)": c.get("submitted_value_masked") or "—",
                "Extracted (Masked)": c.get("extracted_value_masked") or "—",
                "Score": f"{c['similarity_score']:.1f}%" if c.get("similarity_score") is not None else "—",
                "Page": c.get("page_number") or "—",
                "Evidence Excerpt": c.get("evidence_excerpt") or "—",
                "Message": c["message"],
            }
            for c in checks
        ]
        st.dataframe(table_rows, use_container_width=True, hide_index=True)
    else:
        st.write("No check results recorded for this run.")

    st.subheader("Persisted Workflow Audit Events")
    if events:
        event_rows = [
            {
                "Seq": e["sequence_no"],
                "Event": e["event_type"],
                "Stage": e["stage"],
                "Status": e["status"],
                "Timestamp": e["created_at"].strftime("%Y-%m-%d %H:%M:%S UTC"),
                "Payload": str(e.get("safe_payload") or {}),
            }
            for e in events
        ]
        st.dataframe(event_rows, use_container_width=True, hide_index=True)
