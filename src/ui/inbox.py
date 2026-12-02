"""Persisted vendor notification inbox page."""

from html import escape

import streamlit as st

from src.database.repository import VendorRepository
from src.ui.styles import navigate_to, status_badge


def render_inbox_page(repo: VendorRepository) -> None:
    """Render persisted vendor-facing in-app notifications as structured message cards."""
    st.title("Vendor Notification Inbox")
    st.caption(
        "In-app compliance notifications derived deterministically from persisted decisions."
    )

    notifications = repo.get_inbox_notifications(limit=50)
    if not notifications:
        st.info("No notifications delivered yet.")
        return

    for item in notifications:
        decision = str(item.get("decision") or "INFO")
        delivery_status = str(item.get("status") or "DELIVERED")
        sent_at = item["created_at"].strftime("%Y-%m-%d %H:%M:%S UTC")
        run_id_str = str(item["run_id"])

        st.markdown(
            f"""
            <div class="vg-card">
                <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;">
                    <div style="font-size:1.02rem;font-weight:700;color:#0F172A;">
                        {escape(item['subject'])}
                    </div>
                    <div>
                        {status_badge(decision)} &nbsp; {status_badge(delivery_status)}
                    </div>
                </div>
                <div style="font-size:0.82rem;color:#64748B;margin-top:4px;">
                    To: <code>{escape(item['recipient_masked'])}</code> &nbsp;·&nbsp;
                    Run ID: <code>{escape(run_id_str[:8])}</code> &nbsp;·&nbsp;
                    Sent: {escape(sent_at)}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        col_exp, col_btn = st.columns([4, 1])
        with col_exp, st.expander("Read Notification Body", expanded=False):
            st.text(item["body"])
        with col_btn:
            st.button(
                "View Report →",
                key=f"inbox_report_{item['id']}",
                on_click=navigate_to,
                args=("Verification Report", run_id_str),
                use_container_width=True,
            )
