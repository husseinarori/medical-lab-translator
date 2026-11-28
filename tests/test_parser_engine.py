"""Unit tests for parser_engine: extraction, normalization, demographics, and term detection."""

from __future__ import annotations

import json

from app.parser_engine import parse_report, sanitize_text


def test_parse_structured_lab_lines_with_ranges_and_flags() -> None:
    text = """
    Patient Name: Test User
    Age: 34  Sex: Female
    Report Date: 2026-10-20
    WBC: 12.4 10^9/L (4.0 - 11.0) [High]
    Hemoglobin (HGB) = 10.8 g/dL [12.0 - 15.5] L
    CRP: < 5.0 mg/L (< 5.0)
    eGFR: >= 92 mL/min/1.73m2 (>= 90)
    """
    parsed = parse_report(text)

    assert parsed.report_type == "lab"
    assert parsed.detected_patient_age == 34
    assert parsed.detected_patient_sex == "female"
    assert parsed.detected_report_date == "2026-10-20"
    assert len(parsed.markers) == 4

    wbc, hgb, crp, egfr = parsed.markers
    assert wbc.normalized_code == "WBC"
    assert wbc.numeric_value == 12.4
    assert wbc.unit == "10^9/L"
    assert wbc.report_ref_min == 4.0
    assert wbc.report_ref_max == 11.0
    assert wbc.flag_from_report == "HIGH"

    assert hgb.normalized_code == "HGB"
    assert hgb.numeric_value == 10.8
    assert hgb.flag_from_report == "L"

    assert crp.normalized_code == "CRP"
    assert crp.raw_value == "<5.0"
    assert crp.report_ref_max == 5.0

    assert egfr.normalized_code == "EGFR"
    assert egfr.raw_value == ">=92"
    assert egfr.report_ref_min == 90.0


def test_parse_csv_json_and_qualitative_markers() -> None:
    csv_text = (
        "WBC, 6.2, 10^9/L, 4.0-11.0\n"
        "H. pylori Antigen: Positive\n"
        "Hepatitis C: Negative\n"
    )
    parsed_csv = parse_report(csv_text)
    assert len(parsed_csv.markers) == 3
    assert parsed_csv.markers[0].normalized_code == "WBC"
    assert parsed_csv.markers[0].numeric_value == 6.2
    assert parsed_csv.markers[1].qualitative_value == "Positive"
    assert parsed_csv.markers[2].qualitative_value == "Negative"

    json_text = json.dumps(
        {
            "markers": [
                {"name": "GLU", "value": 94, "unit": "mg/dL", "ref_min": 70, "ref_max": 99},
                {"name": "TSH", "value": 2.1, "unit": "mIU/L"},
            ]
        }
    )
    parsed_json = parse_report(json_text)
    assert len(parsed_json.markers) == 2
    assert parsed_json.markers[0].normalized_code == "GLU"
    assert parsed_json.markers[1].normalized_code == "TSH"


def test_parse_mixed_radiology_and_latin_terms() -> None:
    text = """
    ALT: 72 U/L
    IMPRESSION: Mild hepatomegaly and hepatic steatosis.
    Simple cyst in left kidney, bilateral. Lungs unremarkable; no pleural effusion.
    Plan: NPO after midnight, take med BID and PRN pain. F/U in 3 months.
    """
    parsed = parse_report(text)
    assert parsed.report_type == "mixed"
    keys = {t.canonical_key for t in parsed.clinical_terms}
    assert {
        "hepatomegaly",
        "hepatic_steatosis",
        "cyst",
        "bilateral",
        "unremarkable",
        "pleural_effusion",
        "npo",
        "bid_tid_qd",
        "prn",
        "follow_up",
    }.issubset(keys)


def test_parse_radiology_only_and_arabic_demographics() -> None:
    text = """
    العمر: 55  الجنس: ذكر
    Findings: Borderline cardiomegaly without consolidation. R/O fluid overload.
    """
    parsed = parse_report(text)
    assert parsed.report_type == "radiology"
    assert parsed.detected_patient_age == 55
    assert parsed.detected_patient_sex == "male"
    keys = {t.canonical_key for t in parsed.clinical_terms}
    assert "cardiomegaly" in keys
    assert "consolidation" in keys
    assert "rule_out" in keys


def test_sanitize_strips_control_chars() -> None:
    dirty = "WBC:\x00 7.5\x07\r\nHGB:\t 14.0 ≤ 17.5"
    clean = sanitize_text(dirty)
    assert "\x00" not in clean
    assert "\x07" not in clean
    assert "<=" in clean
