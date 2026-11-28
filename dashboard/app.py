"""Interactive Streamlit UI for Medical & Lab Report Translator."""

from __future__ import annotations

import html
import os
import sys
from pathlib import Path
from typing import Any, Optional

import altair as alt
import httpx
import pandas as pd
import streamlit as st

# Ensure project root takes precedence over dashboard/ on sys.path so `dashboard/app.py`
# never shadows the top-level `app/` package when executed via `streamlit run`.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DASHBOARD_DIR = os.path.abspath(str(Path(__file__).resolve().parent))
sys.path = [p for p in sys.path if os.path.abspath(p or ".") != DASHBOARD_DIR]
if str(PROJECT_ROOT) in sys.path:
    sys.path.remove(str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT))
if "app" in sys.modules and not hasattr(sys.modules["app"], "__path__"):
    del sys.modules["app"]

from app.config import APP_NAME, APP_VERSION, get_disclaimer
from app.database import (
    compare_reports,
    delete_report,
    get_marker_trend,
    get_report,
    init_db,
    list_reports,
)
from app.main import run_translation_pipeline
from app.models import (
    EvaluatedMarker,
    LanguageType,
    MarkerStatus,
    ReportAnalysisResponse,
    ReportAnalyzeRequest,
    SexType,
)
from app.reference_knowledge import CLINICAL_TERMS, get_knowledge_catalog

DEFAULT_API_URL = os.getenv("MEDICAL_TRANSLATOR_API_URL", "http://127.0.0.1:8000")

SAMPLE_REPORTS: dict[str, dict[str, Any]] = {
    "cbc_iron_inflammation": {
        "btn_ar": "🩸 فقر الدم والالتهاب",
        "btn_en": "🩸 CBC & Iron Panel",
        "desc_ar": "صورة الدم + الفيريتين + CRP/ESR (أنثى 32 سنة)",
        "desc_en": "CBC + Ferritin + Inflammatory markers (Female, 32y)",
        "title": "CBC & Iron Follow-up Panel",
        "age": 32,
        "sex": "female",
        "text": (
            "Report Date: 2026-11-10\n"
            "WBC: 12.6 10^9/L (4.0 - 11.0) [High]\n"
            "Neutrophils%: 77 % (40 - 75)\n"
            "HGB: 10.6 g/dL (12.0 - 15.5) [Low]\n"
            "MCV: 74.2 fL (80.0 - 100.0) [Low]\n"
            "RDW: 16.4 % (11.5 - 14.5) [High]\n"
            "PLT: 465 10^9/L (150 - 450)\n"
            "Ferritin: 9.5 ng/mL (15 - 150) [Low]\n"
            "CRP: 14.2 mg/L (< 5.0)\n"
            "ESR: 32 mm/hr (0 - 20)\n"
            "Vitamin D: 18.4 ng/mL (30 - 100)"
        ),
    },
    "metabolic_liver_mixed": {
        "btn_ar": "🧪 الأيض والكبد + سونار",
        "btn_en": "🧪 Metabolic + Ultrasound",
        "desc_ar": "السكر والدهون وإنزيمات الكبد + تقرير موجات صوتية",
        "desc_en": "Glucose, lipids, liver enzymes + abdominal ultrasound",
        "title": "Annual Metabolic & Abdominal Ultrasound Review",
        "age": 45,
        "sex": "male",
        "text": (
            "Report Date: 2026-11-15\n"
            "GLU: 114 mg/dL (70 - 99)\n"
            "HbA1c: 6.1 % (4.0 - 5.6)\n"
            "Total Cholesterol: 224 mg/dL\n"
            "LDL: 148 mg/dL\n"
            "HDL: 36 mg/dL\n"
            "Triglycerides: 218 mg/dL\n"
            "ALT: 64 U/L (7 - 45)\n"
            "AST: 46 U/L (8 - 40)\n"
            "Creatinine: 1.0 mg/dL (0.7 - 1.3)\n"
            "BUN: 24 mg/dL (7 - 20)\n\n"
            "ULTRASOUND IMPRESSION:\n"
            "Mild hepatomegaly with diffuse hepatic steatosis (fatty liver).\n"
            "Simple cyst in the left kidney, otherwise unremarkable.\n"
            "Spleen and biliary tree appear WNL. F/U in 3 months."
        ),
    },
    "radiology_latin_clinic": {
        "btn_ar": "🩻 أشعة صدر + لاتيني",
        "btn_en": "🩻 Radiology & Latin",
        "desc_ar": "تقرير أشعة صدر وملاحظات عيادة واختصارات لاتينية",
        "desc_en": "Chest X-ray findings & clinical Latin abbreviations",
        "title": "Chest X-Ray & Outpatient Clinic Note",
        "age": 58,
        "sex": "male",
        "text": (
            "Patient c/o mild SOB on exertion. Hx of HTN and DM.\n"
            "Chest X-Ray Findings:\n"
            "Borderline cardiomegaly. Mild bilateral subsegmental atelectasis at lung bases.\n"
            "No pleural effusion or acute consolidation. Calcification seen in aortic arch.\n"
            "Mediastinum otherwise unremarkable.\n"
            "Plan: NPO after midnight before fasting labs. Continue current meds BID and inhaler PRN.\n"
            "F/U with primary physician to R/O fluid retention."
        ),
    },
    "si_units_conversion": {
        "btn_ar": "🌍 وحدات دولية SI",
        "btn_en": "🌍 SI Units Panel",
        "desc_ar": "تحويل تلقائي لوحدات mmol/L و umol/L و g/L",
        "desc_en": "Automatic conversion for mmol/L, umol/L & g/L units",
        "title": "SI Units Lab Panel",
        "age": 39,
        "sex": "female",
        "text": (
            "Glucose: 6.4 mmol/L\n"
            "HbA1c: 42 mmol/mol\n"
            "Cholesterol: 5.7 mmol/L\n"
            "Creatinine: 72 umol/L\n"
            "Hemoglobin: 128 g/L\n"
            "TSH: 5.4 mIU/L\n"
            "Free T4: 14.5 pmol/L\n"
            "Vitamin D: 48 nmol/L"
        ),
    },
}

_STATUS_THEME: dict[MarkerStatus, dict[str, str]] = {
    "normal": {"fg": "#15803d", "bg": "#dcfce7", "border": "#86efac", "icon": "✓"},
    "low": {"fg": "#b91c1c", "bg": "#fee2e2", "border": "#fca5a5", "icon": "↓"},
    "high": {"fg": "#b91c1c", "bg": "#fee2e2", "border": "#fca5a5", "icon": "↑"},
    "borderline": {"fg": "#b45309", "bg": "#fef3c7", "border": "#fcd34d", "icon": "≈"},
    "needs_context": {"fg": "#1d4ed8", "bg": "#dbeafe", "border": "#93c5fd", "icon": "?"},
}


def _txt(lang: LanguageType, ar: str, en: str) -> str:
    return ar if lang == "ar" else en


def _esc(value: Any) -> str:
    return html.escape(str(value or ""))


def _inject_custom_css(lang: LanguageType) -> None:
    direction_css = (
        """
        .stApp [data-testid="stMainBlockContainer"] {
            direction: rtl;
            text-align: right;
        }
        .stApp code, .stApp pre, .stApp [data-testid="stCode"] {
            direction: ltr;
            text-align: left;
        }
        """
        if lang == "ar"
        else ""
    )

    st.markdown(
        f"""
        <style>
        /* Hide sidebar and collapsed toggle completely to keep layout clean and centered */
        [data-testid="stSidebar"],
        [data-testid="collapsedControl"],
        [data-testid="stSidebarCollapsedControl"] {{
            display: none !important;
        }}
        .stApp {{
            background-color: #f8fafc;
        }}
        .stApp [data-testid="stMainBlockContainer"] {{
            max-width: 1180px;
            padding-top: 1.5rem;
            padding-bottom: 2.5rem;
            margin: 0 auto;
        }}
        {direction_css}
        .mlt-topbar {{
            background: #ffffff;
            border: 1px solid #e2e8f0;
            border-radius: 14px;
            padding: 0.7rem 1.15rem;
            margin-bottom: 0.85rem;
            box-shadow: 0 2px 8px rgba(15, 23, 42, 0.04);
        }}
        .mlt-hero {{
            background: linear-gradient(135deg, #0f766e 0%, #0e7490 55%, #0369a1 100%);
            color: #ffffff;
            padding: 1.6rem 1.85rem;
            border-radius: 18px;
            box-shadow: 0 10px 26px rgba(15, 118, 110, 0.14);
            margin-bottom: 1rem;
        }}
        .mlt-hero-top {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            flex-wrap: wrap;
            gap: 0.75rem;
        }}
        .mlt-hero h1 {{
            margin: 0;
            font-size: 1.75rem;
            font-weight: 700;
            color: #ffffff;
        }}
        .mlt-hero p {{
            margin: 0.45rem 0 0.85rem 0;
            font-size: 0.98rem;
            color: #e0f2fe;
            line-height: 1.6;
        }}
        .mlt-pill-row {{
            display: flex;
            flex-wrap: wrap;
            gap: 0.45rem;
        }}
        .mlt-pill {{
            background: rgba(255, 255, 255, 0.16);
            border: 1px solid rgba(255, 255, 255, 0.25);
            color: #ffffff;
            padding: 0.22rem 0.72rem;
            border-radius: 999px;
            font-size: 0.8rem;
            font-weight: 500;
        }}
        .mlt-conn-badge {{
            background: rgba(255, 255, 255, 0.2);
            border: 1px solid rgba(255, 255, 255, 0.35);
            color: #ffffff;
            padding: 0.28rem 0.85rem;
            border-radius: 999px;
            font-size: 0.8rem;
            font-weight: 600;
        }}
        .mlt-kpi-card {{
            background: #ffffff;
            border: 1px solid #e2e8f0;
            border-top: 4px solid #0f766e;
            border-radius: 12px;
            padding: 0.85rem 1rem;
            box-shadow: 0 2px 6px rgba(15, 23, 42, 0.04);
            text-align: center;
            margin-bottom: 0.6rem;
        }}
        .mlt-kpi-label {{
            font-size: 0.82rem;
            color: #475569;
            font-weight: 600;
            margin-bottom: 0.25rem;
        }}
        .mlt-kpi-value {{
            font-size: 1.55rem;
            font-weight: 700;
            line-height: 1.2;
        }}
        .mlt-badge {{
            padding: 3px 11px;
            border-radius: 999px;
            font-weight: 700;
            font-size: 0.82rem;
            display: inline-block;
            border: 1px solid transparent;
        }}
        .mlt-range-wrap {{
            margin: 0.65rem 0 0.45rem 0;
            direction: ltr;
        }}
        .mlt-range-track {{
            position: relative;
            height: 10px;
            border-radius: 999px;
            background: #e2e8f0;
            overflow: visible;
        }}
        .mlt-range-normal-zone {{
            position: absolute;
            top: 0;
            height: 10px;
            background: #86efac;
            border-radius: 999px;
        }}
        .mlt-range-dot {{
            position: absolute;
            top: -4px;
            width: 16px;
            height: 16px;
            border-radius: 50%;
            border: 2.5px solid #ffffff;
            box-shadow: 0 1px 4px rgba(0, 0, 0, 0.3);
            transform: translateX(-50%);
        }}
        .mlt-range-labels {{
            display: flex;
            justify-content: space-between;
            font-size: 0.74rem;
            color: #64748b;
            margin-top: 4px;
        }}
        .mlt-corr-card {{
            background: #ffffff;
            border: 1px solid #cbd5e1;
            border-inline-start: 5px solid #0284c7;
            border-radius: 12px;
            padding: 1rem 1.15rem;
            margin-bottom: 0.7rem;
            box-shadow: 0 2px 6px rgba(15, 23, 42, 0.04);
        }}
        .mlt-q-card {{
            background: #ffffff;
            border: 1px solid #e2e8f0;
            border-radius: 12px;
            padding: 0.9rem 1.1rem;
            margin-bottom: 0.6rem;
            box-shadow: 0 1px 4px rgba(15, 23, 42, 0.03);
        }}
        .mlt-footer {{
            margin-top: 2rem;
            padding-top: 0.85rem;
            border-top: 1px solid #cbd5e1;
        }}
        .stTabs [data-baseweb="tab-list"] {{
            gap: 0.5rem;
            background: #ffffff;
            padding: 0.38rem;
            border-radius: 12px;
            border: 1px solid #e2e8f0;
            margin-bottom: 0.75rem;
        }}
        .stTabs [data-baseweb="tab"] {{
            border-radius: 8px;
            padding: 0.48rem 1rem;
            font-weight: 600;
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def _check_api_health(api_url: str) -> bool:
    """Verify the target URL belongs to this service's FastAPI health endpoint."""
    try:
        with httpx.Client(timeout=1.5) as client:
            resp = client.get(f"{api_url.rstrip('/')}/health")
            if resp.status_code != 200:
                return False
            payload = resp.json()
            return isinstance(payload, dict) and payload.get("app_name") == APP_NAME
    except (httpx.HTTPError, ValueError):
        return False


def _fetch_history_summaries(
    api_url: str,
    api_online: bool,
    patient_id: Optional[str] = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    if api_online:
        try:
            with httpx.Client(timeout=8.0) as client:
                params: dict[str, Any] = {"limit": limit}
                if patient_id:
                    params["patient_id"] = patient_id
                resp = client.get(f"{api_url.rstrip('/')}/api/v1/reports", params=params)
                if resp.status_code == 200:
                    return resp.json()
        except httpx.HTTPError:
            pass
    init_db()
    return [s.model_dump() for s in list_reports(patient_id=patient_id, limit=limit)]


def _load_saved_report(api_url: str, api_online: bool, report_id: int) -> Optional[ReportAnalysisResponse]:
    if api_online:
        try:
            with httpx.Client(timeout=8.0) as client:
                resp = client.get(f"{api_url.rstrip('/')}/api/v1/reports/{report_id}")
                if resp.status_code == 200:
                    return ReportAnalysisResponse.model_validate(resp.json()["analysis"])
        except httpx.HTTPError:
            pass
    detail = get_report(report_id)
    return detail.analysis if detail else None


def _analyze_via_backend(
    api_url: str,
    use_api: bool,
    req: ReportAnalyzeRequest,
    uploaded_file_bytes: Optional[tuple[str, bytes]] = None,
) -> ReportAnalysisResponse:
    if use_api:
        base = api_url.rstrip("/")
        with httpx.Client(timeout=15.0) as client:
            if uploaded_file_bytes is not None:
                fname, content = uploaded_file_bytes
                data = {
                    "title": req.title or fname,
                    "patient_id": req.patient_id,
                    "sex": req.sex,
                    "language": req.language,
                    "save_to_history": str(req.save_to_history).lower(),
                }
                if req.age is not None:
                    data["age"] = str(req.age)
                if req.report_date:
                    data["report_date"] = req.report_date
                resp = client.post(
                    f"{base}/api/v1/reports/upload",
                    data=data,
                    files={"file": (fname, content, "text/plain")},
                )
            else:
                resp = client.post(f"{base}/api/v1/reports/analyze", json=req.model_dump())
            resp.raise_for_status()
            return ReportAnalysisResponse.model_validate(resp.json())

    init_db()
    return run_translation_pipeline(req)


def _format_markdown_export(analysis: ReportAnalysisResponse) -> str:
    lines = [
        f"# {analysis.title}",
        f"- Date: {analysis.report_date} | Profile: {analysis.patient_id} | Type: {analysis.report_type}",
        "",
        f"> **{analysis.medical_disclaimer}**",
        "",
        "## Summary",
        analysis.overall_summary,
        "",
    ]
    if analysis.markers:
        lines.append("## Lab Biomarkers")
        for m in analysis.markers:
            lines.append(
                f"- **{m.arabic_name} / {m.english_name} ({m.code})**: "
                f"`{m.raw_value} {m.unit or ''}` | Ref: `{m.reference_text}` | **{m.status_label}** — {m.simple_explanation}"
            )
        lines.append("")
    if analysis.clinical_terms:
        lines.append("## Clinical & Radiology Terms")
        for t in analysis.clinical_terms:
            lines.append(f"- **{t.term_display}** ({t.category_label}): {t.simple_explanation}")
        lines.append("")
    if analysis.correlations:
        lines.append("## Cross-Marker Connections")
        for c in analysis.correlations:
            lines.append(f"- **{c.title}**: {c.plain_language_meaning}")
        lines.append("")
    if analysis.doctor_questions:
        lines.append("## Questions to Ask Your Doctor")
        for idx, q in enumerate(analysis.doctor_questions, start=1):
            lines.append(f"{idx}. [{q.priority.upper()} · {q.category}] {q.question}")
        lines.append("")
    return "\n".join(lines)


def _format_questions_copy_block(analysis: ReportAnalysisResponse, lang: LanguageType) -> str:
    header = (
        f"أسئلة مقترحة لمناقشتها مع الطبيب — {analysis.title} ({analysis.report_date})"
        if lang == "ar"
        else f"Questions for My Doctor — {analysis.title} ({analysis.report_date})"
    )
    lines = [header, "=" * 48]
    for idx, q in enumerate(analysis.doctor_questions, start=1):
        lines.append(f"{idx}. [{q.category}] {q.question}")
    lines.append("")
    lines.append(f"⚕️ {analysis.medical_disclaimer}")
    return "\n".join(lines)


def _render_status_badge(status: MarkerStatus, label: str) -> str:
    theme = _STATUS_THEME.get(status, {"fg": "#374151", "bg": "#f3f4f6", "border": "#d1d5db", "icon": "•"})
    return (
        f'<span class="mlt-badge" style="background:{theme["bg"]};color:{theme["fg"]};'
        f'border-color:{theme["border"]};">{theme["icon"]} {_esc(label)}</span>'
    )


def _render_range_gauge(marker: EvaluatedMarker) -> Optional[str]:
    """Render an intuitive horizontal reference-range gauge when numeric bounds exist."""
    val = marker.evaluated_value
    r_min = marker.reference_min
    r_max = marker.reference_max
    if val is None or r_min is None or r_max is None or r_max <= r_min:
        return None

    span = r_max - r_min
    pad = max(span * 0.45, 0.01)
    scale_min = min(r_min - pad, val - span * 0.1)
    if r_min >= 0 and scale_min < 0:
        scale_min = 0.0
    scale_max = max(r_max + pad, val + span * 0.1)
    total = scale_max - scale_min
    if total <= 0:
        return None

    norm_left = max(0.0, min(100.0, ((r_min - scale_min) / total) * 100.0))
    norm_width = max(4.0, min(100.0 - norm_left, ((r_max - r_min) / total) * 100.0))
    dot_pos = max(2.0, min(98.0, ((val - scale_min) / total) * 100.0))
    dot_color = _STATUS_THEME.get(marker.status, {}).get("fg", "#0f766e")

    return (
        '<div class="mlt-range-wrap">'
        '<div class="mlt-range-track">'
        f'<div class="mlt-range-normal-zone" style="left:{norm_left:.1f}%;width:{norm_width:.1f}%;"></div>'
        f'<div class="mlt-range-dot" style="left:{dot_pos:.1f}%;background:{dot_color};"></div>'
        "</div>"
        '<div class="mlt-range-labels">'
        f"<span>Ref Min: {r_min:g}</span>"
        f"<span>Your Value: <strong>{val:g} {_esc(marker.evaluated_unit or '')}</strong></span>"
        f"<span>Ref Max: {r_max:g}</span>"
        "</div>"
        "</div>"
    )


def _render_kpi_strip(analysis: ReportAnalysisResponse, lang: LanguageType) -> None:
    counts = analysis.status_counts
    total = len(analysis.markers)
    items = [
        (_txt(lang, "إجمالي المؤشرات", "Total Markers"), total, "#0f766e"),
        (_txt(lang, "ضمن الطبيعي", "Normal"), counts.get("normal", 0), "#15803d"),
        (_txt(lang, "حدّي للمراقبة", "Borderline"), counts.get("borderline", 0), "#b45309"),
        (_txt(lang, "خارج النطاق", "High / Low"), counts.get("high", 0) + counts.get("low", 0), "#b91c1c"),
        (_txt(lang, "أسئلة الطبيب", "Doctor Questions"), len(analysis.doctor_questions), "#0369a1"),
    ]
    cols = st.columns(5)
    for col, (label, val, color) in zip(cols, items):
        with col:
            st.markdown(
                f'<div class="mlt-kpi-card" style="border-top-color:{color};">'
                f'<div class="mlt-kpi-label">{_esc(label)}</div>'
                f'<div class="mlt-kpi-value" style="color:{color};">{val}</div>'
                "</div>",
                unsafe_allow_html=True,
            )


def _marker_title(m: EvaluatedMarker, show_bilingual: bool) -> str:
    if show_bilingual and m.arabic_name != m.english_name:
        return f"{m.arabic_name} · {m.english_name} ({m.code})"
    return m.display_name


def _render_analysis_view(
    analysis: ReportAnalysisResponse,
    lang: LanguageType,
    show_bilingual: bool = True,
    key_prefix: str = "main",
) -> None:
    st.markdown("---")
    st.subheader(_txt(lang, "📋 ملخص القراءة المبسطة", "📋 Simplified Report Summary"))

    meta_parts = [
        f"📅 {_esc(analysis.report_date)}",
        f"👤 {_esc(analysis.patient_id)}",
        f"🏷️ {_esc(analysis.report_type.upper())}",
    ]
    if analysis.patient_context.age is not None:
        meta_parts.append(f"{_txt(lang, 'العمر:', 'Age:')} {analysis.patient_context.age}")
    if analysis.patient_context.sex != "unknown":
        sex_lbl = {
            "male": _txt(lang, "ذكر", "Male"),
            "female": _txt(lang, "أنثى", "Female"),
        }.get(analysis.patient_context.sex, analysis.patient_context.sex)
        meta_parts.append(f"{_txt(lang, 'الجنس:', 'Sex:')} {sex_lbl}")

    st.caption(" · ".join(meta_parts))
    st.info(analysis.overall_summary)
    _render_kpi_strip(analysis, lang)

    if analysis.markers:
        st.markdown("### " + _txt(lang, "1. المؤشرات المخبرية بالتفصيل", "1. Lab Biomarkers Breakdown"))

        filter_opt = st.radio(
            _txt(lang, "تصفية المؤشرات المعروضة", "Filter Displayed Markers"),
            options=["all", "attention", "normal"],
            format_func=lambda opt: {
                "all": _txt(lang, f"الكل ({len(analysis.markers)})", f"All ({len(analysis.markers)})"),
                "attention": _txt(
                    lang,
                    f"تحتاج انتباهاً / متابعة ({sum(1 for m in analysis.markers if m.status != 'normal')})",
                    f"Needs Attention ({sum(1 for m in analysis.markers if m.status != 'normal')})",
                ),
                "normal": _txt(
                    lang,
                    f"ضمن الطبيعي ({sum(1 for m in analysis.markers if m.status == 'normal')})",
                    f"Normal ({sum(1 for m in analysis.markers if m.status == 'normal')})",
                ),
            }[opt],
            horizontal=True,
            key=f"{key_prefix}_marker_filter",
        )

        filtered_markers = [
            m
            for m in analysis.markers
            if filter_opt == "all"
            or (filter_opt == "attention" and m.status != "normal")
            or (filter_opt == "normal" and m.status == "normal")
        ]

        table_rows = [
            {
                _txt(lang, "المؤشر", "Marker"): _marker_title(m, show_bilingual),
                _txt(lang, "القيمة", "Result"): f"{m.raw_value} {m.unit or ''}".strip(),
                _txt(lang, "المرجع", "Reference"): m.reference_text,
                _txt(lang, "الحالة", "Status"): m.status_label,
                _txt(lang, "المصدر", "Ref Source"): (
                    _txt(lang, "التقرير", "Report")
                    if m.reference_source == "report"
                    else (_txt(lang, "القاموس المرجعي", "Knowledge Base") if m.reference_source == "knowledge_base" else "-")
                ),
                _txt(lang, "الشرح المبسط", "Plain Explanation"): m.simple_explanation,
            }
            for m in filtered_markers
        ]
        if table_rows:
            st.dataframe(pd.DataFrame(table_rows), hide_index=True, width="stretch")

        for m in filtered_markers:
            title_text = _marker_title(m, show_bilingual)
            expanded = m.status != "normal"
            header = f"{_STATUS_THEME.get(m.status, {}).get('icon', '•')} {title_text} — {m.raw_value} {m.unit or ''} ({m.status_label})"
            with st.expander(header, expanded=expanded):
                top_left, top_right = st.columns([2, 1])
                with top_left:
                    st.markdown(_render_status_badge(m.status, m.status_label), unsafe_allow_html=True)
                    st.write(f"**{_txt(lang, 'الفئة:', 'Category:')}** {m.category}")
                with top_right:
                    ref_src_lbl = {
                        "report": _txt(lang, "مرجع التقرير المرفق", "Report Reference"),
                        "knowledge_base": _txt(lang, "القاموس المرجعي الطبي", "Medical Knowledge Base"),
                        "unavailable": _txt(lang, "غير متوفر", "Unavailable"),
                    }.get(m.reference_source, m.reference_source)
                    st.caption(f"📚 {_txt(lang, 'مصدر المرجع:', 'Ref Source:')} {ref_src_lbl}")
                    st.caption(f"📏 `{m.reference_text}`")

                gauge_html = _render_range_gauge(m)
                if gauge_html:
                    st.markdown(gauge_html, unsafe_allow_html=True)

                st.write(f"**{_txt(lang, 'الشرح المبسط:', 'What this measures:')}** {m.simple_explanation}")
                st.write(f"**{_txt(lang, 'لماذا يطلبه الأطباء؟', 'Why it is ordered:')}** {m.why_measured}")

                if m.demographic_note:
                    st.caption(f"👤 {_txt(lang, 'السياق الديموغرافي:', 'Demographic note:')} {m.demographic_note}")
                if m.unit_conversion_note:
                    st.caption(f"🔄 {m.unit_conversion_note}")
                if m.deviation_summary:
                    st.write(f"**{_txt(lang, 'قراءة مقارنة:', 'Comparison:')}** {m.deviation_summary}")
                if m.possible_non_diagnostic_factors:
                    st.write(f"**{_txt(lang, 'أسباب غير تشخيصية شائعة للنقاش مع الطبيب:', 'Common non-diagnostic factors to discuss:')}**")
                    for factor in m.possible_non_diagnostic_factors:
                        st.markdown(f"- {factor}")

    if analysis.clinical_terms:
        st.markdown("### " + _txt(lang, "2. تبسيط المصطلحات الطبية واللاتينية وملاحظات الأشعة", "2. Clinical, Radiology & Latin Terms"))
        for term in analysis.clinical_terms:
            with st.container(border=True):
                st.markdown(f"#### {term.term_display}")
                st.caption(f"{term.category_label} · `{term.matched_text}`")
                st.write(term.simple_explanation)
                if term.context_excerpt:
                    st.caption(f"📄 `{term.context_excerpt}`")
                if term.discussion_tip:
                    st.info(f"💬 {_txt(lang, 'نقطة نقاش للطبيب:', 'Discussion tip:')} {term.discussion_tip}")

    if analysis.correlations:
        st.markdown("### " + _txt(lang, "3. الصورة الشاملة والروابط بين المؤشرات", "3. Cross-Marker & Clinical Correlations"))
        for corr in analysis.correlations:
            tags = ", ".join(corr.involved_markers + corr.involved_terms)
            st.markdown(
                f'<div class="mlt-corr-card">'
                f'<div style="font-size:1.05rem;font-weight:700;color:#0f172a;margin-bottom:0.25rem;">🔗 {_esc(corr.title)}</div>'
                f'<div style="font-size:0.82rem;color:#0369a1;font-weight:600;margin-bottom:0.45rem;">{_esc(corr.category)} · {_esc(tags)}</div>'
                f'<div style="margin-bottom:0.35rem;"><strong>{_esc(_txt(lang, "النمط المرصود:", "Pattern:"))}</strong> {_esc(corr.pattern_summary)}</div>'
                f'<div style="color:#1e293b;line-height:1.55;margin-bottom:0.4rem;">{_esc(corr.plain_language_meaning)}</div>'
                f'<div style="font-size:0.82rem;color:#475569;">ℹ️ {_esc(corr.confidence_note)}</div>'
                "</div>",
                unsafe_allow_html=True,
            )

    st.markdown("### " + _txt(lang, "4. الأسئلة المقترحة لطبيبك (مرتبة حسب الأولوية)", "4. Prioritized Questions for Your Doctor"))
    prio_meta = {
        "high": ("🔴", _txt(lang, "أولوية عالية", "High Priority"), "#b91c1c"),
        "medium": ("🟡", _txt(lang, "أولوية متوسطة", "Medium Priority"), "#b45309"),
        "general": ("🟢", _txt(lang, "متابعة عامة", "General"), "#15803d"),
    }
    for idx, q in enumerate(analysis.doctor_questions, start=1):
        icon, prio_lbl, p_color = prio_meta.get(q.priority, ("🔵", q.priority, "#0369a1"))
        st.markdown(
            f'<div class="mlt-q-card" style="border-inline-start:4px solid {p_color};">'
            f'<div style="font-size:0.8rem;font-weight:700;color:{p_color};margin-bottom:0.25rem;">'
            f'{icon} {_esc(prio_lbl)} · {_esc(q.category)}</div>'
            f'<div style="font-size:0.98rem;font-weight:600;color:#0f172a;margin-bottom:0.25rem;">{idx}. {_esc(q.question)}</div>'
            f'<div style="font-size:0.84rem;color:#475569;">{_esc(q.rationale)}</div>'
            "</div>",
            unsafe_allow_html=True,
        )

    copy_text = _format_questions_copy_block(analysis, lang)
    with st.expander(_txt(lang, "📋 عرض الأسئلة بصيغة جاهزة للنسخ السريع", "📋 Copy-Ready Questions Block")):
        st.code(copy_text, language="markdown")

    if analysis.next_steps_guidance:
        st.markdown("#### " + _txt(lang, "خطوات عملية مقترحة قبل موعدك", "Practical Next Steps"))
        for step in analysis.next_steps_guidance:
            st.markdown(f"- {step}")

    if analysis.unrecognized_lines:
        with st.expander(_txt(lang, "أسطر إضافية لم تُصنّف تلقائياً", "Additional Unparsed Lines")):
            for line in analysis.unrecognized_lines:
                st.code(line)

    col_dl1, col_dl2 = st.columns([1, 2])
    with col_dl1:
        st.download_button(
            label=_txt(lang, "⬇️ تحميل التقرير والأسئلة (Markdown)", "⬇️ Download Summary & Questions (MD)"),
            data=_format_markdown_export(analysis).encode("utf-8"),
            file_name=f"medical_translation_{analysis.report_date}.md",
            mime="text/markdown",
            key=f"{key_prefix}_dl_md",
        )
    with col_dl2:
        st.download_button(
            label=_txt(lang, "⬇️ تحميل قائمة الأسئلة فقط (TXT)", "⬇️ Download Questions List (TXT)"),
            data=copy_text.encode("utf-8"),
            file_name=f"doctor_questions_{analysis.report_date}.txt",
            mime="text/plain",
            key=f"{key_prefix}_dl_txt",
        )


def _apply_sample_preset(sample_key: str) -> None:
    sample = SAMPLE_REPORTS[sample_key]
    st.session_state["input_raw_text"] = sample["text"]
    st.session_state["input_title"] = sample["title"]
    st.session_state["input_age"] = int(sample["age"])
    st.session_state["input_use_age"] = True
    st.session_state["input_sex"] = sample["sex"]


def _clear_inputs() -> None:
    st.session_state["input_raw_text"] = ""
    st.session_state["input_title"] = ""
    st.session_state["input_report_date"] = ""
    st.session_state["input_use_age"] = False
    st.session_state["input_sex"] = "unknown"


def _init_form_defaults() -> None:
    """Start with clean, empty report inputs on initial page load."""
    st.session_state.setdefault("main_language_radio", "ar")
    st.session_state.setdefault("show_bilingual_terms", True)
    st.session_state.setdefault("input_raw_text", "")
    st.session_state.setdefault("input_title", "")
    st.session_state.setdefault("input_age", 30)
    st.session_state.setdefault("input_use_age", False)
    st.session_state.setdefault("input_sex", "unknown")
    st.session_state.setdefault("input_report_date", "")


def main() -> None:
    st.set_page_config(
        page_title=APP_NAME,
        page_icon="🩺",
        layout="wide",
        initial_sidebar_state="collapsed",
    )
    _init_form_defaults()

    # Main-area language & display controls (no sidebar)
    api_url = os.getenv("MEDICAL_TRANSLATOR_API_URL", DEFAULT_API_URL)
    api_online = _check_api_health(api_url)

    lang_preview: LanguageType = st.session_state.get("main_language_radio", "ar")
    _inject_custom_css(lang_preview)

    conn_label = (
        _txt(lang_preview, "🟢 وضع FastAPI النشط", "🟢 FastAPI Active")
        if api_online
        else _txt(lang_preview, "🔵 المحرك المحلي (SQLite)", "🔵 Local SQLite Engine")
    )
    st.markdown(
        f"""
        <div class="mlt-hero">
            <div class="mlt-hero-top">
                <h1>🩺 {_esc(_txt(lang_preview, "مترجم التحاليل والتقارير الطبية", "Medical & Lab Report Translator"))}</h1>
                <span class="mlt-conn-badge">{_esc(conn_label)} · v{_esc(APP_VERSION)}</span>
            </div>
            <p>{_esc(_txt(
                lang_preview,
                "تبسيط الرموز المخبرية والمصطلحات الطبية واللاتينية بلغة واضحة، مقارنتها بالمعدلات المرجعية حسب العمر والجنس، ربط المؤشرات ببعضها، وتحضير أسئلة ذكية لطبيبك.",
                "Translate lab codes and medical/Latin terminology into plain language, compare against demographic-aware reference intervals, uncover cross-marker links, and prepare doctor questions.",
            ))}</p>
            <div class="mlt-pill-row">
                <span class="mlt-pill">{_esc(_txt(lang_preview, "44 مؤشراً مخبرياً", "44 Lab Biomarkers"))}</span>
                <span class="mlt-pill">{_esc(_txt(lang_preview, "29 مصطلح أشعة ولاتيني", "29 Radiology & Latin Terms"))}</span>
                <span class="mlt-pill">{_esc(_txt(lang_preview, "تحويل تلقائي للوحدات", "Auto Unit Conversion"))}</span>
                <span class="mlt-pill">{_esc(_txt(lang_preview, "حفظ ومقارنة عبر الزمن", "SQLite History & Trends"))}</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # Language & bilingual display bar inside the main interface
    with st.container(border=True):
        ctrl_col1, ctrl_col2 = st.columns([1.4, 2.6])
        with ctrl_col1:
            lang: LanguageType = st.radio(
                "🌐 اللغة / Language",
                options=["ar", "en"],
                format_func=lambda x: "العربية (Arabic)" if x == "ar" else "English",
                horizontal=True,
                key="main_language_radio",
            )
        with ctrl_col2:
            st.write("")
            show_bilingual = st.checkbox(
                _txt(lang, "عرض المصطلحات بالعربية والإنجليزية معاً", "Show Arabic + English terms together"),
                key="show_bilingual_terms",
            )

    # Top explicit medical disclaimer
    st.warning(f"⚕️ {get_disclaimer(lang)}")

    tab_analyze, tab_history, tab_trends, tab_glossary = st.tabs(
        [
            _txt(lang, "🔍 تحليل وترجمة تقرير", "🔍 Analyze & Translate"),
            _txt(lang, "🗂️ التقارير المحفوظة والمقارنة", "🗂️ Saved Reports & Compare"),
            _txt(lang, "📈 تتبع مؤشر عبر الزمن", "📈 Biomarker Trends"),
            _txt(lang, "📚 القاموس الطبي", "📚 Medical Glossary"),
        ]
    )

    # ==================== TAB 1: ANALYZE ====================
    with tab_analyze:
        st.markdown(f"**⚡ {_txt(lang, 'نماذج سريعة للتجربة بنقرة واحدة (اختياري):', 'One-Click Sample Reports (Optional):')}**")
        sample_cols = st.columns(len(SAMPLE_REPORTS))
        for col, (s_key, s_data) in zip(sample_cols, SAMPLE_REPORTS.items()):
            with col:
                st.button(
                    s_data["btn_ar" if lang == "ar" else "btn_en"],
                    help=s_data["desc_ar" if lang == "ar" else "desc_en"],
                    key=f"sample_btn_{s_key}",
                    on_click=_apply_sample_preset,
                    args=(s_key,),
                    width="stretch",
                )

        with st.container(border=True):
            st.markdown(f"**👤 {_txt(lang, 'بيانات السياق (اختياري لتحسين دقة المعدلات المرجعية)', 'Demographic Context (Optional for Precision Ranges)')}**")
            col_meta1, col_meta2, col_meta3, col_meta4 = st.columns(4)
            with col_meta1:
                patient_id = st.text_input(_txt(lang, "معرّف الملف", "Profile ID"), value="default")
            with col_meta2:
                use_age = st.checkbox(_txt(lang, "تحديد العمر", "Specify Age"), key="input_use_age")
                age = (
                    st.number_input(
                        _txt(lang, "العمر (سنة)", "Age (years)"),
                        min_value=0,
                        max_value=120,
                        key="input_age",
                    )
                    if use_age
                    else None
                )
            with col_meta3:
                sex_options: list[SexType] = ["unknown", "male", "female"]
                sex: SexType = st.selectbox(
                    _txt(lang, "الجنس", "Sex"),
                    options=sex_options,
                    key="input_sex",
                    format_func=lambda s: {
                        "unknown": _txt(lang, "غير محدد", "Unspecified"),
                        "male": _txt(lang, "ذكر", "Male"),
                        "female": _txt(lang, "أنثى", "Female"),
                    }[s],
                )
            with col_meta4:
                report_date = st.text_input(
                    _txt(lang, "تاريخ التقرير (YYYY-MM-DD)", "Report Date (optional)"),
                    key="input_report_date",
                )

            col_t1, col_t2 = st.columns([3, 1])
            with col_t1:
                title = st.text_input(
                    _txt(lang, "عنوان التقرير (اختياري)", "Report Title (optional)"),
                    placeholder=_txt(lang, "مثال: فحص الدم الشامل - نوفمبر", "e.g., Routine Lab Panel - November"),
                    key="input_title",
                )
            with col_t2:
                st.write("")
                st.write("")
                save_to_history = st.checkbox(
                    _txt(lang, "حفظ في السجل المحلي", "Save to SQLite history"),
                    value=True,
                )

            input_mode = st.radio(
                _txt(lang, "طريقة الإدخال", "Input Method"),
                options=["paste", "upload"],
                format_func=lambda m: (
                    _txt(lang, "لصق أو كتابة النص", "Paste or Type Text")
                    if m == "paste"
                    else _txt(lang, "رفع ملف نصي (.txt / .csv / .json)", "Upload Text File (.txt / .csv / .json)")
                ),
                horizontal=True,
            )

            uploaded_payload: Optional[tuple[str, bytes]] = None
            raw_text = ""
            if input_mode == "paste":
                raw_text = st.text_area(
                    _txt(lang, "نص التحليل المخبري أو تقرير الأشعة / العيادة", "Lab or Medical / Radiology Report Text"),
                    key="input_raw_text",
                    placeholder=_txt(
                        lang,
                        "الصق هنا نتائج التحاليل أو نص تقرير الأشعة...\nمثال:\nHGB: 11.4 g/dL (12.0 - 15.5)\nFerritin: 11 ng/mL\nGLU: 108 mg/dL",
                        "Paste your lab results or radiology/clinical text here...\nExample:\nHGB: 11.4 g/dL (12.0 - 15.5)\nFerritin: 11 ng/mL\nGLU: 108 mg/dL",
                    ),
                    height=220,
                )
            else:
                uploaded_file = st.file_uploader(
                    _txt(lang, "ارفع ملف التقرير", "Upload Report File"),
                    type=["txt", "csv", "tsv", "json", "md", "log"],
                )
                if uploaded_file is not None:
                    raw_bytes = uploaded_file.getvalue()
                    uploaded_payload = (uploaded_file.name, raw_bytes)
                    raw_text = raw_bytes.decode("utf-8", errors="replace")
                    st.text_area(_txt(lang, "معاينة المحتوى", "File Preview"), value=raw_text[:2500], height=160, disabled=True)

            btn_col1, btn_col2 = st.columns([3, 1])
            with btn_col1:
                run_clicked = st.button(
                    _txt(lang, "🚀 تحليل وتبسيط التقرير الآن", "🚀 Analyze & Translate Report"),
                    type="primary",
                    width="stretch",
                )
            with btn_col2:
                st.button(
                    _txt(lang, "🧹 مسح الحقول", "🧹 Clear"),
                    on_click=_clear_inputs,
                    width="stretch",
                )

        if run_clicked:
            if not raw_text.strip() and uploaded_payload is None:
                st.error(_txt(lang, "يرجى لصق نص التقرير أو رفع ملف أو اختيار نموذج تجربة أولاً.", "Please paste report text, upload a file, or pick a sample report first."))
            else:
                try:
                    req = ReportAnalyzeRequest(
                        raw_text=raw_text if raw_text.strip() else "placeholder",
                        title=title.strip() or None,
                        report_date=report_date.strip() or None,
                        patient_id=patient_id.strip() or "default",
                        age=int(age) if age is not None else None,
                        sex=sex,
                        language=lang,
                        save_to_history=save_to_history,
                    )
                    analysis = _analyze_via_backend(
                        api_url=api_url,
                        use_api=api_online,
                        req=req,
                        uploaded_file_bytes=uploaded_payload,
                    )
                    st.session_state["last_analysis"] = analysis
                except Exception as exc:
                    st.error(f"Error analyzing report: {exc}")

        if "last_analysis" in st.session_state:
            _render_analysis_view(
                st.session_state["last_analysis"],
                lang=lang,
                show_bilingual=show_bilingual,
                key_prefix="main",
            )

    # ==================== TAB 2: HISTORY & COMPARE ====================
    with tab_history:
        st.subheader(_txt(lang, "التقارير المحفوظة في SQLite والمقارنة عبر الزمن", "Saved Reports History & Comparison"))
        filter_profile = st.text_input(
            _txt(lang, "تصفية حسب المعرّف (اتركه فارغاً لعرض الكل)", "Filter by Profile ID (leave empty for all)"),
            value="",
        )
        summaries = _fetch_history_summaries(api_url, api_online, patient_id=filter_profile.strip() or None)

        if not summaries:
            st.info(_txt(lang, "لا توجد تقارير محفوظة بعد. حلّل تقريراً مع تفعيل خيار الحفظ أولاً.", "No saved reports yet. Analyze a report with history saving enabled."))
        else:
            st.dataframe(pd.DataFrame(summaries), hide_index=True, width="stretch")

            id_options = {
                s["report_id"]: f"#{s['report_id']} · {s['report_date']} · {s['title']} ({s['patient_id']})"
                for s in summaries
            }

            col_h1, col_h2 = st.columns([3, 1])
            with col_h1:
                selected_id = st.selectbox(
                    _txt(lang, "اختر تقريراً لاستعراض تفاصيله", "Select a report to inspect"),
                    options=list(id_options.keys()),
                    format_func=lambda rid: id_options[rid],
                )
            with col_h2:
                st.write("")
                st.write("")
                if st.button(_txt(lang, "🗑️ حذف التقرير", "🗑️ Delete Report"), width="stretch"):
                    if api_online:
                        try:
                            with httpx.Client(timeout=5.0) as client:
                                client.delete(f"{api_url.rstrip('/')}/api/v1/reports/{selected_id}")
                        except httpx.HTTPError:
                            delete_report(selected_id)
                    else:
                        delete_report(selected_id)
                    st.rerun()

            if st.button(_txt(lang, "📄 عرض تفاصيل التقرير المحدد", "📄 Open Selected Report")):
                loaded = _load_saved_report(api_url, api_online, int(selected_id))
                if loaded is not None:
                    st.session_state["history_loaded_analysis"] = loaded

            if "history_loaded_analysis" in st.session_state:
                _render_analysis_view(
                    st.session_state["history_loaded_analysis"],
                    lang=lang,
                    show_bilingual=show_bilingual,
                    key_prefix="hist",
                )

            if len(summaries) >= 2:
                st.markdown("---")
                st.subheader(_txt(lang, "مقارنة تقريرين عبر الزمن", "Compare Two Saved Reports"))
                comp_col1, comp_col2 = st.columns(2)
                ids_list = list(id_options.keys())
                with comp_col1:
                    prev_id = st.selectbox(
                        _txt(lang, "التقرير الأقدم", "Previous Report"),
                        options=ids_list,
                        index=min(1, len(ids_list) - 1),
                        format_func=lambda rid: id_options[rid],
                        key="prev_comp",
                    )
                with comp_col2:
                    curr_id = st.selectbox(
                        _txt(lang, "التقرير الأحدث", "Current Report"),
                        options=ids_list,
                        index=0,
                        format_func=lambda rid: id_options[rid],
                        key="curr_comp",
                    )
                if st.button(_txt(lang, "⚖️ مقارنة القيم", "⚖️ Compare Biomarkers")):
                    comp_data = None
                    if api_online:
                        try:
                            with httpx.Client(timeout=10.0) as client:
                                c_resp = client.get(
                                    f"{api_url.rstrip('/')}/api/v1/reports/compare/{prev_id}/{curr_id}",
                                    params={"language": lang},
                                )
                                if c_resp.status_code == 200:
                                    comp_data = c_resp.json()
                        except httpx.HTTPError:
                            comp_data = None
                    if comp_data is None:
                        comp_obj = compare_reports(prev_id, curr_id, language=lang)
                        comp_data = comp_obj.model_dump() if comp_obj else None

                    if comp_data:
                        st.info(comp_data["comparison_summary"])
                        st.dataframe(pd.DataFrame(comp_data["comparisons"]), hide_index=True, width="stretch")

    # ==================== TAB 3: TRENDS ====================
    with tab_trends:
        st.subheader(_txt(lang, "تتبع تغير مؤشر محدد عبر الزمن", "Longitudinal Biomarker Trend"))
        catalog = get_knowledge_catalog(language=lang)
        marker_codes = [item["code"] for item in catalog]
        marker_labels = {
            item["code"]: f"{item['code']} — {item['arabic_name']} / {item['english_name']}"
            if show_bilingual
            else f"{item['code']} — {item['arabic_name'] if lang == 'ar' else item['english_name']}"
            for item in catalog
        }

        t_col1, t_col2 = st.columns(2)
        with t_col1:
            trend_marker = st.selectbox(
                _txt(lang, "اختر المؤشر", "Select Biomarker"),
                options=marker_codes,
                format_func=lambda c: marker_labels.get(c, c),
            )
        with t_col2:
            trend_profile = st.text_input(_txt(lang, "معرّف الملف الشخصي للتتبع", "Profile ID for Trend"), value="default")

        trend_data = None
        if api_online:
            try:
                with httpx.Client(timeout=10.0) as client:
                    t_resp = client.get(
                        f"{api_url.rstrip('/')}/api/v1/markers/{trend_marker}/trend",
                        params={"patient_id": trend_profile.strip() or "default", "language": lang},
                    )
                    if t_resp.status_code == 200:
                        trend_data = t_resp.json()
            except httpx.HTTPError:
                trend_data = None
        if trend_data is None:
            init_db()
            trend_data = get_marker_trend(
                marker_code=trend_marker,
                patient_id=trend_profile.strip() or "default",
                language=lang,
            ).model_dump()

        if trend_data:
            st.info(trend_data["trend_summary"])
            points = trend_data.get("points", [])
            if points:
                df_pts = pd.DataFrame(points)
                numeric_df = df_pts.dropna(subset=["evaluated_value"])
                if not numeric_df.empty:
                    chart = (
                        alt.Chart(numeric_df)
                        .mark_line(point=True, color="#0f766e")
                        .encode(
                            x=alt.X("report_date:N", title=_txt(lang, "التاريخ", "Date")),
                            y=alt.Y("evaluated_value:Q", title=trend_data["display_name"]),
                            tooltip=["report_date", "raw_value", "evaluated_value", "evaluated_unit", "status"],
                        )
                        .properties(height=320)
                    )
                    st.altair_chart(chart, width="stretch")
                st.dataframe(df_pts, hide_index=True, width="stretch")

    # ==================== TAB 4: GLOSSARY ====================
    with tab_glossary:
        st.subheader(_txt(lang, "قاموس الرموز المخبرية والمصطلحات الطبية", "Biomarker & Clinical Terminology Glossary"))
        search_q = st.text_input(
            _txt(lang, "ابحث بالرمز أو الاسم (مثل HGB أو Steatosis أو السكر)", "Search code or term (e.g., HGB, Steatosis, Glucose)"),
            value="",
        )

        catalog_items = get_knowledge_catalog(language=lang)
        if search_q.strip():
            q_low = search_q.strip().lower()
            catalog_items = [
                item
                for item in catalog_items
                if q_low in item["code"].lower()
                or q_low in item["english_name"].lower()
                or q_low in item["arabic_name"].lower()
                or any(q_low in a.lower() for a in item["aliases"])
            ]

        st.markdown(f"**{_txt(lang, 'المؤشرات المخبرية:', 'Lab Biomarkers:')} ({len(catalog_items)})**")
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        _txt(lang, "الرمز", "Code"): item["code"],
                        _txt(lang, "الاسم العربي", "Arabic Name"): item["arabic_name"],
                        _txt(lang, "الاسم الإنجليزي", "English Name"): item["english_name"],
                        _txt(lang, "الفئة", "Category"): item["category"],
                        _txt(lang, "الوحدة القياسية", "Standard Unit"): item["default_unit"],
                        _txt(lang, "الشرح المبسط", "Explanation"): (
                            item["simple_explanation_ar"] if lang == "ar" else item["simple_explanation_en"]
                        ),
                    }
                    for item in catalog_items
                ]
            ),
            hide_index=True,
            width="stretch",
        )

        st.markdown(f"**{_txt(lang, 'مصطلحات الأشعة والاختصارات اللاتينية:', 'Radiology & Latin Clinical Terms:')} ({len(CLINICAL_TERMS)})**")
        term_rows = []
        for term in CLINICAL_TERMS.values():
            display = term.term_display_ar if lang == "ar" else term.term_display_en
            expl = term.simple_explanation_ar if lang == "ar" else term.simple_explanation_en
            if search_q.strip():
                q_low = search_q.strip().lower()
                if q_low not in display.lower() and q_low not in expl.lower() and q_low not in term.canonical_key.lower():
                    continue
            term_rows.append(
                {
                    _txt(lang, "المصطلح", "Term"): display,
                    _txt(lang, "التصنيف", "Category"): term.category_ar if lang == "ar" else term.category_en,
                    _txt(lang, "التبسيط", "Plain Explanation"): expl,
                }
            )
        st.dataframe(pd.DataFrame(term_rows), hide_index=True, width="stretch")

    # Bottom explicit medical disclaimer
    st.markdown('<div class="mlt-footer"></div>', unsafe_allow_html=True)
    st.warning(f"⚕️ {get_disclaimer(lang)}")


if __name__ == "__main__":
    main()
