"""Shared enterprise fintech CSS and HTML badge helpers for VendorGuard AI."""

from html import escape

import streamlit as st

_BADGE_STYLES: dict[str, tuple[str, str, str]] = {
    "APPROVED": ("#ECFDF5", "#065F46", "#A7F3D0"),
    "PASS": ("#ECFDF5", "#065F46", "#A7F3D0"),
    "DELIVERED": ("#ECFDF5", "#065F46", "#A7F3D0"),
    "COMPLETED": ("#ECFDF5", "#065F46", "#A7F3D0"),
    "PENDING": ("#FFFBEB", "#92400E", "#FDE68A"),
    "UNKNOWN": ("#FFFBEB", "#92400E", "#FDE68A"),
    "WARNING": ("#FFFBEB", "#92400E", "#FDE68A"),
    "RUNNING": ("#EFF6FF", "#1E40AF", "#BFDBFE"),
    "REJECTED": ("#FEF2F2", "#991B1B", "#FECACA"),
    "FAIL": ("#FEF2F2", "#991B1B", "#FECACA"),
    "FAILED": ("#FEF2F2", "#991B1B", "#FECACA"),
    "BLOCKING": ("#FEF2F2", "#991B1B", "#FECACA"),
}


def inject_global_css() -> None:
    """Inject refined enterprise fintech styling once per page load."""
    st.markdown(
        """
        <style>
        .block-container {
            padding-top: 2.25rem;
            padding-bottom: 2.5rem;
            max-width: 1200px;
        }
        section[data-testid="stSidebar"] > div:first-child {
            padding-top: 2.25rem;
        }
        div[data-testid="stMetric"] {
            background-color: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-radius: 10px;
            padding: 14px 18px;
            box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
        }
        div[data-testid="stMetric"] label {
            color: #475569;
            font-size: 0.82rem;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.03em;
        }
        div[data-testid="stMetricValue"] {
            color: #0F172A;
            font-weight: 700;
        }
        div[data-testid="stForm"] {
            background-color: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-radius: 12px;
            padding: 20px 24px;
            box-shadow: 0 1px 3px rgba(15, 23, 42, 0.05);
        }
        div[data-testid="stDataFrame"] {
            border: 1px solid #E2E8F0;
            border-radius: 10px;
            overflow: hidden;
        }
        .vg-banner {
            background-color: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-left-width: 5px;
            border-radius: 10px;
            padding: 16px 20px;
            margin-bottom: 16px;
            box-shadow: 0 1px 3px rgba(15, 23, 42, 0.05);
        }
        .vg-card {
            background-color: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-radius: 10px;
            padding: 16px 20px;
            margin-bottom: 12px;
            box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
        }
        .vg-section-title {
            font-size: 1.02rem;
            font-weight: 700;
            color: #1E3A8A;
            margin-top: 0.5rem;
            margin-bottom: 0.15rem;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def navigate_to(page: str, run_id: str | None = None) -> None:
    """Callback to switch Streamlit page and optionally select a run."""
    st.session_state["nav_page"] = page
    if run_id is not None:
        st.session_state["selected_run_id"] = run_id


def status_badge(status: str) -> str:
    """Return an inline HTML pill badge for a workflow/check status."""
    key = status.strip().upper()
    bg, fg, border = _BADGE_STYLES.get(key, ("#F1F5F9", "#334155", "#CBD5E1"))
    safe_label = escape(key)
    return (
        f'<span style="display:inline-block;padding:2px 10px;border-radius:999px;'
        f'font-size:0.76rem;font-weight:700;letter-spacing:0.03em;'
        f'background:{bg};color:{fg};border:1px solid {border};">{safe_label}</span>'
    )


def render_decision_banner(
    decision: str,
    title: str,
    subtitle: str,
    summary: str,
) -> None:
    """Render an executive decision summary banner."""
    key = decision.strip().upper()
    _, fg, _ = _BADGE_STYLES.get(key, ("#F1F5F9", "#1E3A8A", "#CBD5E1"))
    badge_html = status_badge(key)
    st.markdown(
        f"""
        <div class="vg-banner" style="border-left-color:{fg};">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;">
                <div>
                    <div style="font-size:1.1rem;font-weight:700;color:#0F172A;">{escape(title)}</div>
                    <div style="font-size:0.84rem;color:#64748B;margin-top:2px;">{escape(subtitle)}</div>
                </div>
                <div>{badge_html}</div>
            </div>
            <div style="margin-top:10px;font-size:0.93rem;color:#334155;">{escape(summary)}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
