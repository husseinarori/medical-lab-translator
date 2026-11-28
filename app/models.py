"""Pydantic models for inputs, parsing, translation, correlations, and persistence."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

SexType = Literal["male", "female", "unknown"]
LanguageType = Literal["ar", "en"]
MarkerStatus = Literal["normal", "low", "high", "borderline", "needs_context"]
ReportType = Literal["lab", "radiology", "clinical", "mixed"]
QuestionPriority = Literal["high", "medium", "general"]
TermSeverityHint = Literal["routine", "discuss_promptly", "context_dependent"]


class PatientContext(BaseModel):
    """Demographic and profile metadata used to contextualize reference ranges."""

    patient_id: str = Field(default="default", min_length=1, max_length=80)
    age: Optional[int] = Field(default=None, ge=0, le=120)
    sex: SexType = Field(default="unknown")
    notes: Optional[str] = Field(default=None, max_length=500)


class ParsedMarker(BaseModel):
    """Raw structured biomarker extracted from input report text."""

    raw_name: str
    normalized_code: Optional[str] = None
    raw_value: str
    numeric_value: Optional[float] = None
    unit: Optional[str] = None
    qualitative_value: Optional[str] = None
    report_ref_min: Optional[float] = None
    report_ref_max: Optional[float] = None
    report_ref_text: Optional[str] = None
    flag_from_report: Optional[str] = None
    line_number: int = 1
    raw_line: str = ""


class ParsedClinicalTerm(BaseModel):
    """Medical, Latin, or radiology term extracted from narrative report text."""

    matched_text: str
    canonical_key: str
    category: str
    line_number: int = 1
    context_excerpt: str = ""


class ParsedReport(BaseModel):
    """Complete intermediate output of parser_engine before clinical translation."""

    raw_text: str
    report_type: ReportType
    markers: list[ParsedMarker] = Field(default_factory=list)
    clinical_terms: list[ParsedClinicalTerm] = Field(default_factory=list)
    unrecognized_lines: list[str] = Field(default_factory=list)
    detected_patient_age: Optional[int] = None
    detected_patient_sex: Optional[SexType] = None
    detected_report_date: Optional[str] = None


class EvaluatedMarker(BaseModel):
    """Translated and reference-evaluated biomarker for end-user presentation."""

    code: str
    display_name: str
    arabic_name: str
    english_name: str
    category: str
    raw_value: str
    numeric_value: Optional[float] = None
    unit: Optional[str] = None
    evaluated_value: Optional[float] = None
    evaluated_unit: Optional[str] = None
    status: MarkerStatus
    status_label: str
    reference_min: Optional[float] = None
    reference_max: Optional[float] = None
    reference_text: str = ""
    reference_source: Literal["report", "knowledge_base", "unavailable"] = "unavailable"
    demographic_note: Optional[str] = None
    unit_conversion_note: Optional[str] = None
    deviation_summary: str = ""
    simple_explanation: str
    why_measured: str
    possible_non_diagnostic_factors: list[str] = Field(default_factory=list)


class EvaluatedClinicalTerm(BaseModel):
    """Human-friendly explanation of a medical, Latin, or radiology term."""

    canonical_key: str
    matched_text: str
    term_display: str
    category: str
    category_label: str
    simple_explanation: str
    severity_hint: TermSeverityHint = "context_dependent"
    context_excerpt: str = ""
    discussion_tip: str = ""


class CorrelationInsight(BaseModel):
    """Logical cross-marker or marker-term relationship synthesized for awareness."""

    id: str
    title: str
    category: str
    involved_markers: list[str] = Field(default_factory=list)
    involved_terms: list[str] = Field(default_factory=list)
    pattern_summary: str
    plain_language_meaning: str
    confidence_note: str
    discussion_points: list[str] = Field(default_factory=list)


class DoctorQuestion(BaseModel):
    """Actionable question prepared for the user to ask their physician."""

    priority: QuestionPriority
    category: str
    question: str
    rationale: str
    related_markers: list[str] = Field(default_factory=list)


class ReportAnalyzeRequest(BaseModel):
    """API request payload for analyzing a raw lab or medical report."""

    raw_text: str = Field(..., min_length=2, max_length=100_000)
    title: Optional[str] = Field(default=None, max_length=200)
    report_date: Optional[str] = Field(default=None, max_length=32)
    patient_id: str = Field(default="default", min_length=1, max_length=80)
    age: Optional[int] = Field(default=None, ge=0, le=120)
    sex: SexType = Field(default="unknown")
    language: LanguageType = Field(default="ar")
    save_to_history: bool = Field(default=True)


class ReportAnalysisResponse(BaseModel):
    """Complete structured translation report returned by the API and UI."""

    report_id: Optional[int] = None
    created_at: str
    report_date: str
    title: str
    patient_id: str
    language: LanguageType
    report_type: ReportType
    patient_context: PatientContext
    medical_disclaimer: str
    overall_summary: str
    status_counts: dict[str, int] = Field(default_factory=dict)
    markers: list[EvaluatedMarker] = Field(default_factory=list)
    clinical_terms: list[EvaluatedClinicalTerm] = Field(default_factory=list)
    unrecognized_lines: list[str] = Field(default_factory=list)
    correlations: list[CorrelationInsight] = Field(default_factory=list)
    doctor_questions: list[DoctorQuestion] = Field(default_factory=list)
    next_steps_guidance: list[str] = Field(default_factory=list)


class SavedReportSummary(BaseModel):
    """Compact summary item for listing stored reports."""

    report_id: int
    title: str
    patient_id: str
    report_type: ReportType
    report_date: str
    created_at: str
    language: LanguageType
    marker_count: int
    abnormal_count: int
    overall_summary: str


class SavedReportDetail(BaseModel):
    """Full stored report payload retrieved from SQLite."""

    report_id: int
    raw_text: str
    analysis: ReportAnalysisResponse


class MarkerTrendPoint(BaseModel):
    """Single historical measurement point for longitudinal marker tracking."""

    report_id: int
    report_title: str
    report_date: str
    created_at: str
    raw_value: str
    numeric_value: Optional[float] = None
    evaluated_value: Optional[float] = None
    evaluated_unit: Optional[str] = None
    status: MarkerStatus
    reference_min: Optional[float] = None
    reference_max: Optional[float] = None


class MarkerTrendResponse(BaseModel):
    """Longitudinal trend series for a single biomarker."""

    marker_code: str
    display_name: str
    patient_id: str
    language: LanguageType
    medical_disclaimer: str
    points: list[MarkerTrendPoint] = Field(default_factory=list)
    trend_summary: str = ""


class MarkerComparisonItem(BaseModel):
    """Side-by-side comparison of one marker between two stored reports."""

    code: str
    display_name: str
    previous_value: Optional[str] = None
    previous_numeric: Optional[float] = None
    previous_status: Optional[MarkerStatus] = None
    current_value: Optional[str] = None
    current_numeric: Optional[float] = None
    current_status: Optional[MarkerStatus] = None
    unit: Optional[str] = None
    delta: Optional[float] = None
    percent_change: Optional[float] = None
    change_direction: Literal["increased", "decreased", "unchanged", "new", "missing"]
    summary: str


class ReportComparisonResponse(BaseModel):
    """Comparison between two saved reports across shared and changed biomarkers."""

    patient_id: str
    language: LanguageType
    medical_disclaimer: str
    previous_report: SavedReportSummary
    current_report: SavedReportSummary
    comparisons: list[MarkerComparisonItem] = Field(default_factory=list)
    comparison_summary: str


class KnowledgeMarkerSummary(BaseModel):
    """Public summary of a biomarker supported by the reference knowledge base."""

    code: str
    english_name: str
    arabic_name: str
    category: str
    default_unit: str
    aliases: list[str]
    simple_explanation_ar: str
    simple_explanation_en: str


class HealthResponse(BaseModel):
    """Service liveness and readiness metadata."""

    status: str
    app_name: str
    version: str
    database_ready: bool
    supported_markers_count: int
    supported_terms_count: int
    medical_disclaimer: str
