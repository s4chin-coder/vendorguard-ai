"""VendorGuard AI — Streamlit application entrypoint."""

import os
from pathlib import Path

import psycopg
import streamlit as st
from psycopg_pool import ConnectionPool
from pydantic import ValidationError

from src.database.connection import apply_schema, create_pool
from src.database.repository import VendorRepository
from src.settings import PolicyConfig, Settings, get_settings, load_blocklist, load_policy
from src.ui.dashboard import render_dashboard_page
from src.ui.inbox import render_inbox_page
from src.ui.report import render_report_page
from src.ui.styles import inject_global_css, status_badge
from src.ui.submit import render_submit_page


def _sync_streamlit_secrets() -> None:
    """Populate os.environ from Streamlit Cloud Secrets before settings are loaded."""
    if Path(".env").exists():
        return
    try:
        updated = False
        for key, value in st.secrets.items():
            if isinstance(value, (str, int, float, bool)):
                cleaned = str(value).strip()
                if cleaned and os.environ.get(key) != cleaned:
                    os.environ[key] = cleaned
                    updated = True
        if updated:
            get_settings.cache_clear()
    except FileNotFoundError:
        pass


@st.cache_resource
def _get_runtime_resources() -> tuple[Settings, PolicyConfig, ConnectionPool]:
    _sync_streamlit_secrets()
    settings = get_settings()
    policy = load_policy()
    pool = create_pool(
        settings.database_url,
        min_size=settings.database_pool_min_size,
        max_size=settings.database_pool_max_size,
    )
    apply_schema(pool)
    repo = VendorRepository(pool)
    repo.seed_blocklist(load_blocklist().entries)
    return settings, policy, pool


def main() -> None:
    st.set_page_config(
        page_title="VendorGuard AI — Vendor KYC & Compliance",
        page_icon="🛡️",
        layout="wide",
    )
    inject_global_css()

    try:
        settings, policy, pool = _get_runtime_resources()
    except (ValidationError, OSError, psycopg.Error) as exc:
        st.error(f"Startup configuration or database connection failed: {exc}")
        st.stop()
        return

    repo = VendorRepository(pool)

    pages = [
        "New Submission",
        "Verification Report",
        "Dashboard & History",
        "Vendor Inbox",
    ]
    default_page = st.session_state.get("nav_page", "New Submission")
    default_idx = pages.index(default_page) if default_page in pages else 0

    with st.sidebar:
        st.markdown(
            """
            <div style="padding:4px 0 10px 0;">
                <div style="font-size:1.3rem;font-weight:800;color:#1E3A8A;letter-spacing:-0.01em;">
                    🛡️ VendorGuard AI
                </div>
                <div style="font-size:0.82rem;color:#475569;margin-top:2px;">
                    Automated Vendor KYC &amp; Compliance Engine
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        env_label = "PRODUCTION" if settings.app_env == "production" else settings.app_env.upper()
        st.markdown(
            f"{status_badge(env_label)} &nbsp; "
            f"<span style='font-size:0.8rem;color:#64748B;'>Policy v{policy.policy_version} · Scope {policy.country_scope}</span>",
            unsafe_allow_html=True,
        )
        st.divider()
        selected_page = st.radio("Navigation", options=pages, index=default_idx)
        st.session_state["nav_page"] = selected_page
        st.divider()
        st.caption(
            "Internal format, cross-document consistency, and policy checks only. "
            "No government GST/PAN API, bank penny-drop, or external sanctions screening."
        )

    if selected_page == "New Submission":
        render_submit_page(repo, policy, settings)
    elif selected_page == "Verification Report":
        render_report_page(repo)
    elif selected_page == "Dashboard & History":
        render_dashboard_page(repo)
    else:
        render_inbox_page(repo)


if __name__ == "__main__":
    main()
