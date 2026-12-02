"""Streamlit AppTest smoke test across all navigation pages."""

import os
from pathlib import Path

import pytest
from dotenv import load_dotenv
from streamlit.testing.v1 import AppTest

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
