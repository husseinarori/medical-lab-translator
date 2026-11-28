"""Tests for translator_engine (classification, demographics, units) and correlator_engine."""

from __future__ import annotations

import pytest

from app.correlator_engine import build_correlations_and_questions
from app.models import PatientContext
from app.parser_engine import parse_report
from app.translator_engine import translate_report


def test_all_five_marker_statuses_and_unit_conversions() -> None:
    text = """
    WBC: 7.2 10^9/L
    HGB: 100 g/L
    ALT: 110 U/L
    Glucose: 6.2 mmol/L
    Sodium: 134.5 mmol/L
    Custom Mystery Assay: 42 units
    HCV Antibody: Equivocal
    """
    parsed = parse_report(text)
    ctx = PatientContext(age=30, sex="male")
    markers, _, counts = translate_report(parsed, ctx, language="en")
    by_code = {m.code: m for m in markers}

    # WBC 7.2 -> normal
    assert by_code["WBC"].status == "normal"

    # HGB 100 g/L -> converted to 10.0 g/dL (< 13.5 for adult male) -> low
    assert by_code["HGB"].evaluated_value == pytest.approx(10.0)
    assert by_code["HGB"].evaluated_unit == "g/dL"
    assert by_code["HGB"].status == "low"
    assert by_code["HGB"].unit_conversion_note is not None

    # ALT 110 U/L -> high
    assert by_code["ALT"].status == "high"

    # Glucose 6.2 mmol/L -> ~111.7 mg/dL -> borderline (100-125)
    assert by_code["GLU"].evaluated_value == pytest.approx(111.7116, rel=1e-2)
    assert by_code["GLU"].status == "borderline"

    # Sodium 134.5 mmol/L -> within 10% span (1.0) below 135 -> borderline
    assert by_code["NA"].status == "borderline"

    # Unknown marker without ref range and Equivocal qualitative -> needs_context
    assert by_code["CUSTOM_MYSTERY_ASSAY"].status == "needs_context"
    assert by_code["HCV_ANTIBODY"].status == "needs_context"

    assert counts["normal"] == 1
    assert counts["low"] == 1
    assert counts["high"] == 1
    assert counts["borderline"] == 2
    assert counts["needs_context"] == 2


def test_demographic_awareness_sex_and_age() -> None:
    # HGB 12.6 g/dL: normal for adult female (12.0-15.5), low for adult male (13.5-17.5)
    parsed_hgb = parse_report("HGB: 12.6 g/dL")
    female_markers, _, _ = translate_report(parsed_hgb, PatientContext(age=30, sex="female"), "ar")
    male_markers, _, _ = translate_report(parsed_hgb, PatientContext(age=30, sex="male"), "ar")
    assert female_markers[0].status == "normal"
    assert male_markers[0].status == "low"

    # ESR 25 mm/hr: normal for female >=50 (0-30), high for male <50 (0-15)
    parsed_esr = parse_report("ESR: 25 mm/hr")
    older_f, _, _ = translate_report(parsed_esr, PatientContext(age=58, sex="female"), "en")
    young_m, _, _ = translate_report(parsed_esr, PatientContext(age=28, sex="male"), "en")
    assert older_f[0].status == "normal"
    assert young_m[0].status == "high"

    # ALP 240 U/L: normal for child age 10 (60-350), high for adult age 40 (40-130)
    parsed_alp = parse_report("ALP: 240 U/L")
    child_alp, _, _ = translate_report(parsed_alp, PatientContext(age=10, sex="male"), "en")
    adult_alp, _, _ = translate_report(parsed_alp, PatientContext(age=40, sex="male"), "en")
    assert child_alp[0].status == "normal"
    assert adult_alp[0].status == "high"


def test_incompatible_unit_triggers_needs_context() -> None:
    parsed = parse_report("Creatinine: 5.5 apples/bucket")
    markers, _, _ = translate_report(parsed, PatientContext(age=35, sex="male"), "en")
    assert markers[0].status == "needs_context"
    assert "could not be matched" in (markers[0].unit_conversion_note or "")


def test_asymmetric_reference_range_borderline_vs_low() -> None:
    ctx = PatientContext(age=30, sex="female")
    low_ferritin, _, _ = translate_report(parse_report("Ferritin: 10 ng/mL"), ctx, "en")
    borderline_ferritin, _, _ = translate_report(parse_report("Ferritin: 14.2 ng/mL"), ctx, "en")
    assert low_ferritin[0].status == "low"
    assert borderline_ferritin[0].status == "borderline"


def test_correlation_engine_detects_clinical_patterns_and_questions() -> None:
    text = """
    HGB: 10.2 g/dL
    MCV: 72.0 fL
    Ferritin: 110 ng/mL
    CRP: 24.0 mg/L
    ESR: 36 mm/hr
    GLU: 118 mg/dL
    TG: 210 mg/dL
    HDL: 34 mg/dL
    ALT: 68 U/L
    Impression: Mild hepatic steatosis.
    """
    parsed = parse_report(text)
    ctx = PatientContext(age=44, sex="male")
    markers, terms, _ = translate_report(parsed, ctx, language="ar")
    correlations, questions, summary, next_steps = build_correlations_and_questions(
        markers, terms, ctx, language="ar"
    )

    corr_ids = {c.id for c in correlations}
    assert "iron_anemia_axis" in corr_ids
    assert "anemia_esr_link" in corr_ids
    assert "cardiometabolic_synergy" in corr_ids
    assert len(questions) >= 3
    assert questions[0].priority == "high"
    assert "مؤشراً" in summary
    assert len(next_steps) >= 2


def test_all_normal_report_still_provides_preventive_question() -> None:
    parsed = parse_report("WBC: 6.5 10^9/L\nHGB: 14.5 g/dL\nGLU: 86 mg/dL")
    ctx = PatientContext(age=30, sex="male")
    markers, terms, _ = translate_report(parsed, ctx, language="en")
    correlations, questions, summary, _ = build_correlations_and_questions(
        markers, terms, ctx, language="en"
    )
    assert len(correlations) == 0
    assert len(questions) == 1
    assert questions[0].priority == "general"
    assert "3 normal" in summary
