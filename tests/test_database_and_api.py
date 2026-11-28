"""Integration tests for SQLite persistence, trend comparison, and FastAPI endpoints."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.database import compare_reports, get_marker_trend, list_reports
from app.main import app


def test_health_and_root_endpoints() -> None:
    with TestClient(app) as client:
        root_resp = client.get("/")
        assert root_resp.status_code == 200
        assert "medical_disclaimer" in root_resp.json()

        health = client.get("/health")
        assert health.status_code == 200
        data = health.json()
        assert data["status"] == "ok"
        assert data["database_ready"] is True
        assert data["supported_markers_count"] >= 30
        assert data["supported_terms_count"] >= 20
        assert "not a medical diagnostic tool" in data["medical_disclaimer"].lower()


def test_analyze_save_history_compare_and_trends_via_api() -> None:
    with TestClient(app) as client:
        r1 = client.post(
            "/api/v1/reports/analyze",
            json={
                "raw_text": "HGB: 10.5 g/dL\nFerritin: 10 ng/mL\nGLU: 116 mg/dL",
                "title": "Baseline Labs",
                "report_date": "2026-08-01",
                "patient_id": "patient_a",
                "age": 31,
                "sex": "female",
                "language": "ar",
                "save_to_history": True,
            },
        )
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["report_id"] is not None
        assert "تنويه طبي" in d1["medical_disclaimer"]
        assert d1["status_counts"]["low"] == 2
        assert d1["status_counts"]["borderline"] == 1
        assert len(d1["correlations"]) >= 1
        assert len(d1["doctor_questions"]) >= 1

        r2 = client.post(
            "/api/v1/reports/analyze",
            json={
                "raw_text": "HGB: 12.4 g/dL\nFerritin: 34 ng/mL\nGLU: 95 mg/dL\nTSH: 2.2 mIU/L",
                "title": "Follow-up Labs",
                "report_date": "2026-11-01",
                "patient_id": "patient_a",
                "age": 31,
                "sex": "female",
                "language": "ar",
                "save_to_history": True,
            },
        )
        assert r2.status_code == 200
        d2 = r2.json()
        assert d2["report_id"] != d1["report_id"]

        # List history
        hist = client.get("/api/v1/reports", params={"patient_id": "patient_a"})
        assert hist.status_code == 200
        items = hist.json()
        assert len(items) == 2
        assert items[0]["report_id"] == d2["report_id"]

        # Retrieve report detail
        detail = client.get(f"/api/v1/reports/{d1['report_id']}")
        assert detail.status_code == 200
        assert detail.json()["analysis"]["title"] == "Baseline Labs"

        # Longitudinal marker trend for HGB
        trend = client.get(
            "/api/v1/markers/HGB/trend",
            params={"patient_id": "patient_a", "language": "en"},
        )
        assert trend.status_code == 200
        trend_data = trend.json()
        assert trend_data["marker_code"] == "HGB"
        assert len(trend_data["points"]) == 2
        assert trend_data["points"][0]["evaluated_value"] == pytest.approx(10.5)
        assert trend_data["points"][1]["evaluated_value"] == pytest.approx(12.4)
        assert "Upward trend" in trend_data["trend_summary"]

        # Compare two reports
        comp = client.get(
            f"/api/v1/reports/compare/{d1['report_id']}/{d2['report_id']}",
            params={"language": "en"},
        )
        assert comp.status_code == 200
        comp_data = comp.json()
        by_code = {c["code"]: c for c in comp_data["comparisons"]}
        assert by_code["HGB"]["change_direction"] == "increased"
        assert by_code["HGB"]["delta"] == pytest.approx(1.9)
        assert by_code["GLU"]["change_direction"] == "decreased"
        assert by_code["TSH"]["change_direction"] == "new"

        # Delete first report and verify cascade
        del_resp = client.delete(f"/api/v1/reports/{d1['report_id']}")
        assert del_resp.status_code == 200
        assert client.get(f"/api/v1/reports/{d1['report_id']}").status_code == 404
        assert len(list_reports(patient_id="patient_a")) == 1
        assert len(get_marker_trend("HGB", patient_id="patient_a").points) == 1


def test_upload_endpoint_and_validation() -> None:
    with TestClient(app) as client:
        # Valid text upload
        content = b"WBC: 8.1 10^9/L\nALT: 22 U/L\nImpression: Unremarkable liver."
        resp = client.post(
            "/api/v1/reports/upload",
            data={"patient_id": "upload_user", "language": "en", "age": "40", "sex": "male"},
            files={"file": ("lab_scan.txt", content, "text/plain")},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["report_type"] == "mixed"
        assert body["report_id"] is not None
        assert "Important Medical Disclaimer" in body["medical_disclaimer"]

        # Reject unsupported extension
        bad_ext = client.post(
            "/api/v1/reports/upload",
            files={"file": ("malware.exe", b"MZ...", "application/octet-stream")},
        )
        assert bad_ext.status_code == 415

        # Reject empty file
        empty_resp = client.post(
            "/api/v1/reports/upload",
            files={"file": ("empty.txt", b"", "text/plain")},
        )
        assert empty_resp.status_code == 400

        # Reject binary null bytes disguised as .txt
        bin_resp = client.post(
            "/api/v1/reports/upload",
            files={"file": ("fake.txt", b"\x00\x01\x02\x03", "text/plain")},
        )
        assert bin_resp.status_code == 400


def test_knowledge_catalog_endpoint_and_missing_compare(isolated_db: Path) -> None:
    assert isolated_db.name == "test_medical_reports.db"
    with TestClient(app) as client:
        all_markers = client.get("/api/v1/knowledge/markers", params={"language": "en"})
        assert all_markers.status_code == 200
        assert len(all_markers.json()) >= 30

        filtered = client.get("/api/v1/knowledge/markers", params={"q": "ferritin", "language": "ar"})
        assert filtered.status_code == 200
        assert any(item["code"] == "FERRITIN" for item in filtered.json())

        assert compare_reports(999, 1000) is None
        missing_comp = client.get("/api/v1/reports/compare/999/1000")
        assert missing_comp.status_code == 404
