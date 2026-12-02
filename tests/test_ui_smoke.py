"""Streamlit AppTest smoke and cross-page navigation regression tests."""

import os
from pathlib import Path
from uuid import UUID

import pytest
from dotenv import load_dotenv
from streamlit.testing.v1 import AppTest

from src.database.connection import create_pool
from src.database.repository import VendorRepository
from src.settings import Settings

APP_PATH = str(Path(__file__).resolve().parent.parent / "app.py")


def test_streamlit_app_renders_all_pages_without_errors() -> None:
    load_dotenv()
    if not os.getenv("DATABASE_URL"):
        pytest.skip("DATABASE_URL not set; skipping Streamlit AppTest smoke test")

    at = AppTest.from_file(APP_PATH, default_timeout=15)
    at.run()
    assert not at.exception

    for page_name in (
        "Verification Report",
        "Dashboard & History",
        "Vendor Inbox",
        "New Submission",
    ):
        at.sidebar.radio[0].set_value(page_name).run()
        assert not at.exception


def test_open_verification_report_navigation_from_submit() -> None:
    load_dotenv()
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        pytest.skip("DATABASE_URL not set; skipping Streamlit navigation regression test")

    at = AppTest.from_file(APP_PATH, default_timeout=45)
    at.run()
    assert not at.exception

    # Load blocklist_hit scenario and submit via the UI form
    at.selectbox[0].set_value("blocklist_hit").run()
    apply_btn = next(b for b in at.button if b.label == "Apply Scenario to Form")
    apply_btn.click().run()
    assert not at.exception

    submit_btn = next(b for b in at.button if b.label == "Run Onboarding Verification")
    submit_btn.click().run()
    assert not at.exception

    created_run_id = at.session_state["selected_run_id"]
    try:
        open_report_btn = next(b for b in at.button if b.label == "Open Verification Report →")
        open_report_btn.click().run()
        assert not at.exception

        assert at.sidebar.radio[0].value == "Verification Report"
        assert at.title[0].value == "Verification Report & Audit Trail"
        assert at.session_state["selected_run_id"] == created_run_id
    finally:
        settings = Settings()
        pool = create_pool(settings.database_url, min_size=1, max_size=2)
        try:
            VendorRepository(pool).delete_run_submission(UUID(created_run_id))
        finally:
            pool.close()
