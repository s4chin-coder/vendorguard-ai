"""Dashboard, persistent run history, and vendor notification inbox pages."""

import streamlit as st

from src.database.repository import VendorRepository
from src.utils.logger import mask_gstin, mask_pan


def render_dashboard_page(repo: VendorRepository) -> None:
    """Render decision metrics and persistent run history."""
    col_title, col_reset = st.columns([4, 1])
    with col_title:
        st.header("Onboarding Dashboard & Run History")
    with col_reset:
        if st.button("Reset Demo Data", help="Clears all runs and registered test vendors; keeps blocklist."):
            repo.clear_demo_history()
            st.session_state.pop("selected_run_id", None)
            st.rerun()

    runs = repo.list_runs(limit=100)
    total = len(runs)
    approved = sum(1 for r in runs if r.get("decision") == "APPROVED")
    pending = sum(1 for r in runs if r.get("decision") == "PENDING")
    rejected = sum(1 for r in runs if r.get("decision") == "REJECTED")

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Total Runs", total)
    m2.metric("Approved", approved)
    m3.metric("Pending", pending)
    m4.metric("Rejected", rejected)

    if not runs:
        st.info("No runs found in PostgreSQL yet.")
        return

    decision_filter = st.multiselect(
        "Filter by Decision",
        options=["APPROVED", "PENDING", "REJECTED"],
        default=["APPROVED", "PENDING", "REJECTED"],
    )
    filtered = [
        r for r in runs if (r.get("decision") in decision_filter or r.get("decision") is None)
    ]

    rows = [
        {
            "Run ID": str(r["id"])[:8],
            "Legal Name": r["legal_name"],
            "GSTIN (Masked)": mask_gstin(r["gstin"]),
            "PAN (Masked)": mask_pan(r["pan"]),
            "Status": r["status"],
            "Decision": r.get("decision") or "—",
            "Started At": r["started_at"].strftime("%Y-%m-%d %H:%M:%S UTC"),
            "Summary": r.get("decision_summary") or "—",
        }
        for r in filtered
    ]
    st.dataframe(rows, use_container_width=True, hide_index=True)

    if filtered:
        selected_for_view = st.selectbox(
            "Inspect Run in Verification Report",
            options=[str(r["id"]) for r in filtered],
            format_func=lambda rid: next(
                (f"{r['legal_name']} ({rid[:8]})" for r in filtered if str(r["id"]) == rid),
                rid,
            ),
        )
        if st.button("Open Selected Run Report"):
            st.session_state["selected_run_id"] = selected_for_view
            st.session_state["nav_page"] = "Verification Report"
            st.rerun()


def render_inbox_page(repo: VendorRepository) -> None:
    """Render persisted vendor-facing in-app notification inbox."""
    st.header("Vendor Notification Inbox (In-App Channel)")
    st.caption("All notifications are derived deterministically from persisted decisions.")

    notifications = repo.get_inbox_notifications(limit=50)
    if not notifications:
        st.info("No notifications delivered yet.")
        return

    for item in notifications:
        decision = item.get("decision") or "INFO"
        badge = "✅" if decision == "APPROVED" else ("⛔" if decision == "REJECTED" else "⏳")
        title = f"{badge} {item['subject']} — {item['status']}"
        with st.expander(title, expanded=False):
            st.write(
                f"**Recipient:** `{item['recipient_masked']}` | "
                f"**Run ID:** `{str(item['run_id'])[:8]}` | "
                f"**Sent:** {item['created_at'].strftime('%Y-%m-%d %H:%M:%S UTC')}"
            )
            st.text(item["body"])
