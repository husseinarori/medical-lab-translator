"""Pytest fixtures ensuring isolated temporary SQLite databases for each test."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


@pytest.fixture(autouse=True)
def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point MEDICAL_TRANSLATOR_DB_PATH to a clean per-test SQLite file."""
    db_file = tmp_path / "test_medical_reports.db"
    monkeypatch.setenv("MEDICAL_TRANSLATOR_DB_PATH", str(db_file))
    return db_file
