"""Translate extracted biomarkers and clinical terms into human-friendly evaluations."""

from __future__ import annotations

from typing import Optional

from app.config import BORDERLINE_SPAN_RATIO
from app.models import (
    EvaluatedClinicalTerm,
    EvaluatedMarker,
    LanguageType,
    MarkerStatus,
    ParsedClinicalTerm,
    ParsedMarker,
    ParsedReport,
    PatientContext,
)
from app.reference_knowledge import (
    CLINICAL_TERMS,
    LAB_MARKERS,
    MarkerKnowledge,
    ReferenceBand,
    normalize_unit_key,
    select_reference_band,
)

_STATUS_LABELS: dict[LanguageType, dict[MarkerStatus, str]] = {
    "ar": {
        "normal": "ضمن المعدل الطبيعي",
        "low": "منخفض عن المعدل المرجعي",
        "high": "مرتفع عن المعدل المرجعي",
        "borderline": "حدّي (قريب من الحد الفاصل)",
        "needs_context": "يحتاج إلى سياق ومراجعة",
    },
    "en": {
        "normal": "Normal",
        "low": "Low",
        "high": "High",
        "borderline": "Borderline",
        "needs_context": "Needs Context",
    },
}

_NORMAL_QUAL_TOKENS = {"negative", "non-reactive", "nonreactive", "normal", "absent", "nil", "none", "not detected", "سلبي", "طبيعي"}


def _evaluate_numeric_status(
    value: float,
    raw_value: str,
    ref_min: Optional[float],
    ref_max: Optional[float],
    borderline_low_min: Optional[float] = None,
    borderline_high_max: Optional[float] = None,
) -> MarkerStatus:
    """Classify a numeric value into normal, low, high, borderline, or needs_context."""
    if ref_min is None and ref_max is None:
        return "needs_context"

    # Respect inequality prefix like "< 5.0" when reference is "< 5.0"
    if raw_value.startswith("<") and ref_max is not None and value <= ref_max:
        return "normal"
    if raw_value.startswith(">") and ref_min is not None and value >= ref_min:
        return "normal"

    # Explicit clinical borderline bands (e.g., Glucose 100-125, HbA1c 5.7-6.4, VitD 20-29)
    if borderline_high_max is not None and ref_max is not None:
        if ref_max < value <= borderline_high_max:
            return "borderline"
    if borderline_low_min is not None and ref_min is not None:
        if borderline_low_min <= value < ref_min:
            return "borderline"

    lower_ok = True if ref_min is None else value >= ref_min
    upper_ok = True if ref_max is None else value <= ref_max
    if lower_ok and upper_ok:
        return "normal"

    # Span-based borderline margin capped by percentage of the respective bound
    # so wide asymmetric bands (e.g. Ferritin 15-150) do not over-expand low margins.
    span_margin: Optional[float] = None
    if ref_min is not None and ref_max is not None and ref_max > ref_min:
        span_margin = (ref_max - ref_min) * BORDERLINE_SPAN_RATIO

    if ref_min is not None and value < ref_min:
        lower_margin = ref_min * BORDERLINE_SPAN_RATIO
        if span_margin is not None:
            lower_margin = min(span_margin, lower_margin)
        if borderline_low_min is None and ref_min > 0 and (ref_min - value) <= lower_margin:
            return "borderline"
        return "low"

    if ref_max is not None and value > ref_max:
        upper_margin = ref_max * BORDERLINE_SPAN_RATIO
        if span_margin is not None:
            upper_margin = min(span_margin, upper_margin)
        if borderline_high_max is None and ref_max > 0 and (value - ref_max) <= upper_margin:
            return "borderline"
        return "high"

    return "needs_context"


def _format_ref_text(ref_min: Optional[float], ref_max: Optional[float], unit: Optional[str]) -> str:
    u = f" {unit}" if unit else ""
    if ref_min is not None and ref_max is not None:
        return f"{ref_min:g} - {ref_max:g}{u}"
    if ref_max is not None:
        return f"<= {ref_max:g}{u}"
    if ref_min is not None:
        return f">= {ref_min:g}{u}"
    return "-"


def _build_deviation_summary(
    status: MarkerStatus,
    value: Optional[float],
    ref_min: Optional[float],
    ref_max: Optional[float],
    unit: Optional[str],
    language: LanguageType,
) -> str:
    u = f" {unit}" if unit else ""
    if status == "normal":
        return "القيمة تقع ضمن النطاق المرجعي المعتاد." if language == "ar" else "Value falls within the expected reference range."
    if status == "needs_context" or value is None:
        return (
            "تتطلب هذه النتيجة قراءة من الطبيب ضمن سياق الأعراض أو مرجع المختبر."
            if language == "ar"
            else "Requires clinician review with symptom history or lab-specific reference criteria."
        )
    if status == "borderline":
        if ref_max is not None and value > ref_max:
            diff = value - ref_max
            return (
                f"أعلى من الحد الأعلى بشكل طفيف بمقدار {diff:.2f}{u} (ضمن المنطقة الحدّية)."
                if language == "ar"
                else f"Slightly above upper limit by {diff:.2f}{u} (borderline range)."
            )
        if ref_min is not None and value < ref_min:
            diff = ref_min - value
            return (
                f"أقل من الحد الأدنى بشكل طفيف بمقدار {diff:.2f}{u} (ضمن المنطقة الحدّية)."
                if language == "ar"
                else f"Slightly below lower limit by {diff:.2f}{u} (borderline range)."
            )
    if status == "high" and ref_max is not None:
        diff = value - ref_max
        return (
            f"أعلى من الحد المرجعي ({ref_max:g}{u}) بمقدار {diff:.2f}{u}."
            if language == "ar"
            else f"Above reference upper bound ({ref_max:g}{u}) by {diff:.2f}{u}."
        )
    if status == "low" and ref_min is not None:
        diff = ref_min - value
        return (
            f"أقل من الحد المرجعي ({ref_min:g}{u}) بمقدار {diff:.2f}{u}."
            if language == "ar"
            else f"Below reference lower bound ({ref_min:g}{u}) by {diff:.2f}{u}."
        )
    return ""


def _evaluate_known_marker(
    parsed: ParsedMarker,
    kb: MarkerKnowledge,
    context: PatientContext,
    language: LanguageType,
) -> EvaluatedMarker:
    band: ReferenceBand
    demo_note: str
    band, demo_note = select_reference_band(kb, age=context.age, sex=context.sex)

    display_name = f"{kb.arabic_name} ({kb.code})" if language == "ar" else f"{kb.english_name} ({kb.code})"
    category = kb.category_ar if language == "ar" else kb.category_en
    explanation = kb.simple_explanation_ar if language == "ar" else kb.simple_explanation_en
    why_measured = kb.why_measured_ar if language == "ar" else kb.why_measured_en

    # Qualitative result for known marker
    if parsed.numeric_value is None:
        q_val = (parsed.qualitative_value or parsed.raw_value).strip()
        q_lower = q_val.lower()
        status: MarkerStatus = "normal" if q_lower in _NORMAL_QUAL_TOKENS else "needs_context"
        return EvaluatedMarker(
            code=kb.code,
            display_name=display_name,
            arabic_name=kb.arabic_name,
            english_name=kb.english_name,
            category=category,
            raw_value=parsed.raw_value,
            numeric_value=None,
            unit=parsed.unit,
            evaluated_value=None,
            evaluated_unit=parsed.unit,
            status=status,
            status_label=_STATUS_LABELS[language][status],
            reference_min=band.ref_min,
            reference_max=band.ref_max,
            reference_text=parsed.report_ref_text or _format_ref_text(band.ref_min, band.ref_max, kb.default_unit),
            reference_source="knowledge_base",
            demographic_note=demo_note or None,
            deviation_summary=_build_deviation_summary(status, None, None, None, None, language),
            simple_explanation=explanation,
            why_measured=why_measured,
            possible_non_diagnostic_factors=[],
        )

    # Numeric evaluation + unit normalization
    eval_val: Optional[float] = parsed.numeric_value
    eval_unit: str = kb.default_unit
    conversion_note: Optional[str] = None
    unit_incompatible = False

    if parsed.unit:
        u_key = normalize_unit_key(parsed.unit)
        default_key = normalize_unit_key(kb.default_unit)
        if u_key == default_key:
            eval_unit = kb.default_unit
        elif u_key in kb.unit_conversions:
            conv = kb.unit_conversions[u_key]
            eval_val = round(parsed.numeric_value * conv.factor + conv.offset, 4)
            eval_unit = conv.canonical_unit
            if abs(conv.factor - 1.0) > 1e-6 or abs(conv.offset) > 1e-6:
                conversion_note = (
                    f"تم تحويل القيمة تلقائياً من {parsed.numeric_value:g} {parsed.unit} إلى {eval_val:g} {eval_unit}"
                    if language == "ar"
                    else f"Automatically converted {parsed.numeric_value:g} {parsed.unit} to {eval_val:g} {eval_unit}"
                )
        else:
            unit_incompatible = True

    # Determine reference range source
    use_report_ref = False
    if parsed.report_ref_min is not None or parsed.report_ref_max is not None:
        # Use report range directly if no unit conversion changed scale or if unit is incompatible with KB
        if conversion_note is None:
            use_report_ref = True

    if unit_incompatible and not use_report_ref:
        status = "needs_context"
        ref_min = band.ref_min
        ref_max = band.ref_max
        ref_source: str = "knowledge_base"
        ref_text = _format_ref_text(ref_min, ref_max, kb.default_unit)
        note_extra = (
            f"وحدة القياس المرفقة ({parsed.unit}) غير مطابقة للوحدة القياسية ({kb.default_unit})؛ يرجى التحقق مع المختبر."
            if language == "ar"
            else f"Reported unit ({parsed.unit}) could not be matched to standard unit ({kb.default_unit}); verify with lab sheet."
        )
        conversion_note = note_extra
        eval_val = parsed.numeric_value
        eval_unit = parsed.unit or kb.default_unit
    elif use_report_ref:
        ref_min = parsed.report_ref_min
        ref_max = parsed.report_ref_max
        ref_source = "report"
        ref_text = parsed.report_ref_text or _format_ref_text(ref_min, ref_max, parsed.unit or kb.default_unit)
        eval_val = parsed.numeric_value
        eval_unit = parsed.unit or kb.default_unit
        # Keep clinical borderline upper/lower awareness if units align with KB
        b_low = band.borderline_low_min if not unit_incompatible and band.ref_min == ref_min else None
        b_high = band.borderline_high_max if not unit_incompatible and band.ref_max == ref_max else None
        status = _evaluate_numeric_status(
            eval_val,
            parsed.raw_value,
            ref_min,
            ref_max,
            borderline_low_min=b_low,
            borderline_high_max=b_high,
        )
    else:
        ref_min = band.ref_min
        ref_max = band.ref_max
        ref_source = "knowledge_base"
        ref_text = _format_ref_text(ref_min, ref_max, eval_unit)
        assert eval_val is not None
        status = _evaluate_numeric_status(
            eval_val,
            parsed.raw_value,
            ref_min,
            ref_max,
            borderline_low_min=band.borderline_low_min,
            borderline_high_max=band.borderline_high_max,
        )

    factors: list[str] = []
    if status == "low":
        factors = list(kb.low_factors_ar if language == "ar" else kb.low_factors_en)
    elif status == "high":
        factors = list(kb.high_factors_ar if language == "ar" else kb.high_factors_en)
    elif status == "borderline":
        if ref_max is not None and eval_val is not None and eval_val > ref_max:
            factors = list(kb.high_factors_ar if language == "ar" else kb.high_factors_en)
        elif ref_min is not None and eval_val is not None and eval_val < ref_min:
            factors = list(kb.low_factors_ar if language == "ar" else kb.low_factors_en)

    return EvaluatedMarker(
        code=kb.code,
        display_name=display_name,
        arabic_name=kb.arabic_name,
        english_name=kb.english_name,
        category=category,
        raw_value=parsed.raw_value,
        numeric_value=parsed.numeric_value,
        unit=parsed.unit,
        evaluated_value=eval_val,
        evaluated_unit=eval_unit,
        status=status,
        status_label=_STATUS_LABELS[language][status],
        reference_min=ref_min,
        reference_max=ref_max,
        reference_text=ref_text,
        reference_source=ref_source,  # type: ignore[arg-type]
        demographic_note=demo_note or None,
        unit_conversion_note=conversion_note,
        deviation_summary=_build_deviation_summary(status, eval_val, ref_min, ref_max, eval_unit, language),
        simple_explanation=explanation,
        why_measured=why_measured,
        possible_non_diagnostic_factors=factors,
    )


def _evaluate_unknown_marker(parsed: ParsedMarker, language: LanguageType) -> EvaluatedMarker:
    """Handle biomarkers present in the report that are outside the built-in dictionary."""
    code = parsed.raw_name.upper().replace(" ", "_")[:32]
    if parsed.numeric_value is not None and (parsed.report_ref_min is not None or parsed.report_ref_max is not None):
        status = _evaluate_numeric_status(
            parsed.numeric_value,
            parsed.raw_value,
            parsed.report_ref_min,
            parsed.report_ref_max,
        )
        ref_source = "report"
        ref_text = parsed.report_ref_text or _format_ref_text(parsed.report_ref_min, parsed.report_ref_max, parsed.unit)
    else:
        q_lower = (parsed.qualitative_value or "").lower()
        status = "normal" if q_lower in _NORMAL_QUAL_TOKENS else "needs_context"
        ref_source = "unavailable"
        ref_text = parsed.report_ref_text or ("غير متوفر في التقرير" if language == "ar" else "Not provided in report")

    explanation = (
        "هذا المؤشر غير مدرج تفصيلياً في القاموس المدمج حالياً؛ اعتمدنا في تقييمه على النطاق المرجعي المذكور بالتقرير إن وُجد."
        if language == "ar"
        else "This test is outside the built-in glossary; evaluation relies on the reference range printed in your report if present."
    )
    why = (
        "يُنصح بسؤال الطبيب عن الغرض المحدد لطلب هذا التحليل وتفسير قيمته."
        if language == "ar"
        else "Ask your healthcare provider why this specific marker was ordered and how it fits your case."
    )

    return EvaluatedMarker(
        code=code,
        display_name=parsed.raw_name,
        arabic_name=parsed.raw_name,
        english_name=parsed.raw_name,
        category="فحوصات إضافية" if language == "ar" else "Additional Tests",
        raw_value=parsed.raw_value,
        numeric_value=parsed.numeric_value,
        unit=parsed.unit,
        evaluated_value=parsed.numeric_value,
        evaluated_unit=parsed.unit,
        status=status,
        status_label=_STATUS_LABELS[language][status],
        reference_min=parsed.report_ref_min,
        reference_max=parsed.report_ref_max,
        reference_text=ref_text,
        reference_source=ref_source,  # type: ignore[arg-type]
        deviation_summary=_build_deviation_summary(
            status,
            parsed.numeric_value,
            parsed.report_ref_min,
            parsed.report_ref_max,
            parsed.unit,
            language,
        ),
        simple_explanation=explanation,
        why_measured=why,
        possible_non_diagnostic_factors=[],
    )


def translate_clinical_terms(
    parsed_terms: list[ParsedClinicalTerm],
    language: LanguageType,
) -> list[EvaluatedClinicalTerm]:
    """Translate extracted medical, Latin, and radiology terms into plain language."""
    evaluated: list[EvaluatedClinicalTerm] = []
    for item in parsed_terms:
        kb_term = CLINICAL_TERMS.get(item.canonical_key)
        if not kb_term:
            continue
        evaluated.append(
            EvaluatedClinicalTerm(
                canonical_key=kb_term.canonical_key,
                matched_text=item.matched_text,
                term_display=kb_term.term_display_ar if language == "ar" else kb_term.term_display_en,
                category=kb_term.category,
                category_label=kb_term.category_ar if language == "ar" else kb_term.category_en,
                simple_explanation=kb_term.simple_explanation_ar if language == "ar" else kb_term.simple_explanation_en,
                severity_hint=kb_term.severity_hint,
                context_excerpt=item.context_excerpt,
                discussion_tip=kb_term.discussion_tip_ar if language == "ar" else kb_term.discussion_tip_en,
            )
        )
    return evaluated


def translate_report(
    parsed_report: ParsedReport,
    context: PatientContext,
    language: LanguageType = "ar",
) -> tuple[list[EvaluatedMarker], list[EvaluatedClinicalTerm], dict[str, int]]:
    """Evaluate all parsed markers and clinical terms for a report."""
    evaluated_markers: list[EvaluatedMarker] = []
    for m in parsed_report.markers:
        if m.normalized_code and m.normalized_code in LAB_MARKERS:
            evaluated_markers.append(
                _evaluate_known_marker(m, LAB_MARKERS[m.normalized_code], context, language)
            )
        else:
            evaluated_markers.append(_evaluate_unknown_marker(m, language))

    evaluated_terms = translate_clinical_terms(parsed_report.clinical_terms, language)

    counts: dict[str, int] = {
        "normal": 0,
        "low": 0,
        "high": 0,
        "borderline": 0,
        "needs_context": 0,
    }
    for em in evaluated_markers:
        counts[em.status] = counts.get(em.status, 0) + 1

    return evaluated_markers, evaluated_terms, counts
