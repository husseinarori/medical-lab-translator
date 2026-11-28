"""Smoke tests for the interactive Streamlit dashboard."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

APP_PATH = Path(__file__).resolve().parent.parent / "dashboard" / "app.py"


def test_dashboard_imports_cleanly_when_dashboard_dir_is_first_on_sys_path() -> None:
    """Ensure `dashboard/app.py` does not shadow top-level `app/` under `streamlit run`."""
    project_root = APP_PATH.parent.parent
    dashboard_dir = APP_PATH.parent
    script = (
        "import runpy, sys; "
        f"sys.path.insert(0, {str(dashboard_dir)!r}); "
        f"runpy.run_path({str(APP_PATH)!r}, run_name='__not_main__')"
    )
    res = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(project_root),
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert res.returncode == 0, f"stderr:\n{res.stderr}\nstdout:\n{res.stdout}"


def test_streamlit_dashboard_no_sidebar_empty_default_and_language_switch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify sidebar removal, empty default report input, main-area language toggle, and analysis flow."""
    monkeypatch.setenv("MEDICAL_TRANSLATOR_API_URL", "http://127.0.0.1:19999")

    at = AppTest.from_file(APP_PATH)
    at.run(timeout=30)

    assert not at.exception
    assert len(at.error) == 0

    # Sidebar must have no widgets at all
    assert len(at.sidebar) == 0

    # Report text and title must be empty by default on initial open
    assert at.session_state["input_raw_text"] == ""
    assert at.session_state["input_title"] == ""

    # Top + bottom disclaimers present in main UI
    assert len(at.warning) >= 2

    # Clicking Analyze while empty shows user-friendly validation message without crashing
    analyze_btn = [b for b in at.button if "تحليل وتبسيط" in b.label][0]
    analyze_btn.click().run(timeout=30)
    assert not at.exception
    assert len(at.error) == 1

    # Click one-click sample button for mixed metabolic + ultrasound report
    metabolic_btn = [b for b in at.button if "الأيض" in b.label][0]
    metabolic_btn.click().run(timeout=30)
    assert not at.exception
    assert "hepatic steatosis" in at.session_state["input_raw_text"]

    # Run analysis on loaded sample
    analyze_btn = [b for b in at.button if "تحليل وتبسيط" in b.label][0]
    analyze_btn.click().run(timeout=30)
    assert not at.exception
    assert len(at.error) == 0
    assert len(at.dataframe) >= 4
    assert len(at.code) >= 1

    # Switch main-area language radio (at.radio[0]) to English and verify
    lang_radio = [r for r in at.radio if r.key == "main_language_radio"][0]
    lang_radio.set_value("en").run(timeout=30)
    assert not at.exception
    assert len(at.error) == 0
    assert sum("not a medical diagnostic tool" in w.value.lower() for w in at.warning) >= 2

    analyze_btn_en = [b for b in at.button if "Analyze & Translate" in b.label][0]
    analyze_btn_en.click().run(timeout=30)
    assert not at.exception
    assert len(at.error) == 0
