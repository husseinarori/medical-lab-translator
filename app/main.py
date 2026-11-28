"""FastAPI application and end-to-end report translation pipeline."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware

from app.config import APP_NAME, APP_VERSION, MAX_UPLOAD_BYTES, get_disclaimer
from app.correlator_engine import build_correlations_and_questions
from app.database import (
    check_db_ready,
    compare_reports,
    delete_report,
    get_marker_trend,
    get_report,
    init_db,
    list_reports,
    save_report,
)
from app.models import (
    HealthResponse,
    KnowledgeMarkerSummary,
    LanguageType,
    MarkerTrendResponse,
    PatientContext,
    ReportAnalysisResponse,
    ReportAnalyzeRequest,
    ReportComparisonResponse,
    SavedReportDetail,
    SavedReportSummary,
    SexType,
)
from app.parser_engine import parse_report
from app.reference_knowledge import CLINICAL_TERMS, LAB_MARKERS, get_knowledge_catalog
from app.translator_engine import translate_report

_ALLOWED_UPLOAD_EXTENSIONS = {".txt", ".csv", ".tsv", ".json", ".md", ".log"}


def run_translation_pipeline(request: ReportAnalyzeRequest) -> ReportAnalysisResponse:
    """Execute full parse -> evaluate -> correlate -> optional SQLite persistence flow."""
    parsed = parse_report(request.raw_text)

    effective_age = request.age if request.age is not None else parsed.detected_patient_age
    effective_sex: SexType = (
        request.sex
        if request.sex != "unknown"
        else (parsed.detected_patient_sex or "unknown")
    )
    now_utc = datetime.now(timezone.utc)
    effective_date = (
        request.report_date
        or parsed.detected_report_date
        or now_utc.strftime("%Y-%m-%d")
    )
    default_title = (
        f"تقرير طبي/مخبري ({effective_date})"
        if request.language == "ar"
        else f"Medical/Lab Report ({effective_date})"
    )
    title = (request.title or "").strip() or default_title

    context = PatientContext(
        patient_id=request.patient_id,
        age=effective_age,
        sex=effective_sex,
    )

    markers, terms, status_counts = translate_report(
        parsed,
        context=context,
        language=request.language,
    )
    correlations, questions, summary, next_steps = build_correlations_and_questions(
        markers=markers,
        terms=terms,
        context=context,
        language=request.language,
    )

    response = ReportAnalysisResponse(
        report_id=None,
        created_at=now_utc.isoformat(),
        report_date=effective_date,
        title=title,
        patient_id=request.patient_id,
        language=request.language,
        report_type=parsed.report_type,
        patient_context=context,
        medical_disclaimer=get_disclaimer(request.language),
        overall_summary=summary,
        status_counts=status_counts,
        markers=markers,
        clinical_terms=terms,
        unrecognized_lines=parsed.unrecognized_lines,
        correlations=correlations,
        doctor_questions=questions,
        next_steps_guidance=next_steps,
    )

    if request.save_to_history:
        response = save_report(parsed.raw_text, response)

    return response


def _decode_uploaded_bytes(raw_bytes: bytes) -> str:
    """Safely decode uploaded text files without raising on common regional encodings."""
    if b"\x00" in raw_bytes:
        raise HTTPException(
            status_code=400,
            detail="Uploaded file appears to be binary. Please upload a plain text, CSV, or JSON report.",
        )
    for encoding in ("utf-8-sig", "utf-8", "cp1256", "latin-1"):
        try:
            text = raw_bytes.decode(encoding)
            if text.strip():
                return text
        except UnicodeDecodeError:
            continue
    raise HTTPException(status_code=400, detail="Could not decode uploaded file as readable text.")


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Initialize SQLite storage cleanly on application startup."""
    init_db()
    yield


app = FastAPI(
    title=APP_NAME,
    version=APP_VERSION,
    description=(
        "Educational medical & laboratory report translator for simplifying medical terminology, "
        "comparing values against demographic-aware reference intervals, mapping cross-marker patterns, "
        "and generating physician discussion questions."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/", tags=["system"])
def root() -> dict[str, str]:
    """Root informational endpoint with mandatory medical disclaimer."""
    return {
        "app": APP_NAME,
        "version": APP_VERSION,
        "docs": "/docs",
        "health": "/health",
        "medical_disclaimer": get_disclaimer("ar"),
    }


@app.get("/health", response_model=HealthResponse, tags=["system"])
def health_check() -> HealthResponse:
    """Healthcheck endpoint reporting DB status and knowledge base coverage."""
    init_db()
    return HealthResponse(
        status="ok",
        app_name=APP_NAME,
        version=APP_VERSION,
        database_ready=check_db_ready(),
        supported_markers_count=len(LAB_MARKERS),
        supported_terms_count=len(CLINICAL_TERMS),
        medical_disclaimer=get_disclaimer("en"),
    )


@app.post("/api/v1/reports/analyze", response_model=ReportAnalysisResponse, tags=["reports"])
def analyze_report_endpoint(payload: ReportAnalyzeRequest) -> ReportAnalysisResponse:
    """Analyze pasted laboratory or clinical/radiology report text."""
    if not payload.raw_text.strip():
        raise HTTPException(status_code=400, detail="Report text cannot be empty.")
    return run_translation_pipeline(payload)


@app.post("/api/v1/reports/upload", response_model=ReportAnalysisResponse, tags=["reports"])
async def upload_report_endpoint(
    file: UploadFile = File(...),
    title: Optional[str] = Form(default=None),
    report_date: Optional[str] = Form(default=None),
    patient_id: str = Form(default="default"),
    age: Optional[int] = Form(default=None),
    sex: SexType = Form(default="unknown"),
    language: LanguageType = Form(default="ar"),
    save_to_history: bool = Form(default=True),
) -> ReportAnalysisResponse:
    """Upload and analyze a plain-text, CSV, or JSON medical/lab report file."""
    filename = Path(file.filename or "report.txt").name
    suffix = Path(filename).suffix.lower()
    if suffix and suffix not in _ALLOWED_UPLOAD_EXTENSIONS:
        raise HTTPException(
            status_code=415,
            detail=f"Unsupported file type '{suffix}'. Allowed text formats: {sorted(_ALLOWED_UPLOAD_EXTENSIONS)}.",
        )

    raw_bytes = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Uploaded file exceeds maximum allowed size ({MAX_UPLOAD_BYTES // (1024 * 1024)} MB).",
        )
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    text = _decode_uploaded_bytes(raw_bytes)
    req = ReportAnalyzeRequest(
        raw_text=text,
        title=title or filename,
        report_date=report_date,
        patient_id=patient_id,
        age=age,
        sex=sex,
        language=language,
        save_to_history=save_to_history,
    )
    return run_translation_pipeline(req)


@app.get("/api/v1/reports", response_model=list[SavedReportSummary], tags=["history"])
def list_saved_reports_endpoint(
    patient_id: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[SavedReportSummary]:
    """List saved historical reports, optionally filtered by patient profile."""
    return list_reports(patient_id=patient_id, limit=limit)


@app.get("/api/v1/reports/compare/{previous_id}/{current_id}", response_model=ReportComparisonResponse, tags=["history"])
def compare_reports_endpoint(
    previous_id: int,
    current_id: int,
    language: LanguageType = Query(default="ar"),
) -> ReportComparisonResponse:
    """Compare biomarker shifts between two saved reports."""
    result = compare_reports(previous_id, current_id, language=language)
    if result is None:
        raise HTTPException(status_code=404, detail="One or both report IDs were not found.")
    return result


@app.get("/api/v1/reports/{report_id}", response_model=SavedReportDetail, tags=["history"])
def get_report_detail_endpoint(report_id: int) -> SavedReportDetail:
    """Fetch complete stored analysis and original report text by report ID."""
    detail = get_report(report_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"Report {report_id} not found.")
    return detail


@app.delete("/api/v1/reports/{report_id}", tags=["history"])
def delete_report_endpoint(report_id: int) -> dict[str, object]:
    """Delete a stored report and its marker history."""
    deleted = delete_report(report_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Report {report_id} not found.")
    return {"deleted": True, "report_id": report_id}


@app.get("/api/v1/markers/{marker_code}/trend", response_model=MarkerTrendResponse, tags=["trends"])
def marker_trend_endpoint(
    marker_code: str,
    patient_id: str = Query(default="default"),
    language: LanguageType = Query(default="ar"),
) -> MarkerTrendResponse:
    """Track a single biomarker across all saved reports over time."""
    return get_marker_trend(marker_code=marker_code, patient_id=patient_id, language=language)


@app.get("/api/v1/knowledge/markers", response_model=list[KnowledgeMarkerSummary], tags=["knowledge"])
def knowledge_markers_endpoint(
    language: LanguageType = Query(default="ar"),
    q: Optional[str] = Query(default=None),
) -> list[KnowledgeMarkerSummary]:
    """List supported biomarkers and plain-language explanations."""
    items = get_knowledge_catalog(language=language)
    if q:
        needle = q.strip().lower()
        items = [
            item
            for item in items
            if needle in item["code"].lower()
            or needle in item["english_name"].lower()
            or needle in item["arabic_name"].lower()
            or any(needle in alias.lower() for alias in item["aliases"])
        ]
    return [KnowledgeMarkerSummary(**item) for item in items]
