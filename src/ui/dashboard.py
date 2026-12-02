"""Dashboard and persistent run history page."""

from uuid import UUID

import streamlit as st

from src.database.repository import VendorRepository
from src.ui.styles import navigate_to
from src.utils.logger import mask_gstin, mask_pan


def render_dashboard_page(repo: VendorRepository) -> None:
    """Render KPI metrics, filters, and persistent run history."""
    col_title, col_reset = st.columns([4, 1])
    with col_title:
        st.title("Onboarding Dashboard & Run History")
        st.caption("Real-time audit metrics reconstructed directly from PostgreSQL.")
    with col_reset:
        st.write("")
        if st.button(
            "Reset Demo Data",
            help="Clears all runs and registered test vendors; keeps blocklist.",
            use_container_width=True,
        ):
            repo.clear_demo_history()
            st.session_state.pop("selected_run_id", None)
            st.session_state.pop("last_run_summary", None)
            st.rerun()

    runs = repo.list_runs(limit=100)
    total = len(runs)
    approved = sum(1 for r in runs if r.get("decision") == "APPROVED")
    pending = sum(1 for r in runs if r.get("decision") == "PENDING")
    rejected = sum(1 for r in runs if r.get("decision") == "REJECTED")
    approval_rate = (approved / total * 100.0) if total > 0 else 0.0

    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("Total Submissions", total)
    m2.metric("Approved", approved)
    m3.metric("Pending Review", pending)
    m4.metric("Rejected", rejected)
    m5.metric("Approval Rate", f"{approval_rate:.1f}%")

    if not runs:
        st.info("No runs found in PostgreSQL yet. Submit a vendor on the New Submission page.")
        return

    st.divider()
    f1, f2 = st.columns([2, 2])
    with f1:
        search_query = st.text_input(
            "Search by Vendor Name or Run ID",
            placeholder="e.g. Acme or 879b6817",
        ).strip().lower()
    with f2:
        decision_filter = st.multiselect(
            "Filter by Decision",
            options=["APPROVED", "PENDING", "REJECTED"],
            default=["APPROVED", "PENDING", "REJECTED"],
        )

    filtered = [
        r
        for r in runs
        if (r.get("decision") in decision_filter or r.get("decision") is None)
        and (
            not search_query
            or search_query in r["legal_name"].lower()
            or search_query in str(r["id"]).lower()
        )
    ]

    rows = [
        {
            "Run ID": str(r["id"])[:8],
            "Vendor Name": r["legal_name"],
            "GSTIN (Masked)": mask_gstin(r["gstin"]),
            "PAN (Masked)": mask_pan(r["pan"]),
            "Workflow": r["status"],
            "Decision": r.get("decision") or "—",
            "Started (UTC)": r["started_at"].strftime("%Y-%m-%d %H:%M:%S"),
            "Summary": r.get("decision_summary") or "—",
        }
        for r in filtered
    ]
    st.dataframe(rows, use_container_width=True, hide_index=True)

    if filtered:
        c_sel, c_open, c_del = st.columns([2.6, 1.2, 1.2])
        with c_sel:
            selected_for_view = st.selectbox(
                "Select Run",
                options=[str(r["id"]) for r in filtered],
                format_func=lambda rid: next(
                    (
                        f"{r['legal_name']} — {r.get('decision') or r['status']} ({rid[:8]})"
                        for r in filtered
                        if str(r["id"]) == rid
                    ),
                    rid,
                ),
            )
        with c_open:
            st.write("")
            st.write("")
            st.button(
                "Open Report →",
                key="dash_open_report",
                type="primary",
                use_container_width=True,
                on_click=navigate_to,
                args=("Verification Report", selected_for_view),
            )
        with c_del:
            st.write("")
            st.write("")
            if st.button(
                "Delete Selected Run",
                key="dash_delete_run",
                use_container_width=True,
                help="Deletes this submission, run, and any registered vendor created by it.",
            ):
                repo.delete_run_submission(UUID(selected_for_view))
                if st.session_state.get("selected_run_id") == selected_for_view:
                    st.session_state.pop("selected_run_id", None)
                last_summary = st.session_state.get("last_run_summary")
                if isinstance(last_summary, dict) and last_summary.get("run_id") == selected_for_view:
                    st.session_state.pop("last_run_summary", None)
                st.rerun()
