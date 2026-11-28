"""Local SQLite persistence, historical marker trend tracking, and report comparison."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional

from app.config import get_db_path, get_disclaimer
from app.models import (
    LanguageType,
    MarkerComparisonItem,
    MarkerTrendPoint,
    MarkerTrendResponse,
    ReportAnalysisResponse,
    ReportComparisonResponse,
    SavedReportDetail,
    SavedReportSummary,
)
from app.reference_knowledge import LAB_MARKERS, resolve_marker_code


@contextmanager
def _get_connection(db_path: Optional[Path] = None) -> Iterator[sqlite3.Connection]:
    resolved = db_path or get_db_path()
    resolved.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(resolved), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Optional[Path] = None) -> Path:
    """Create database tables and indexes if they do not exist."""
    resolved = db_path or get_db_path()
    with _get_connection(resolved) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                patient_id TEXT NOT NULL DEFAULT 'default',
                title TEXT NOT NULL,
                report_type TEXT NOT NULL,
                report_date TEXT NOT NULL,
                created_at TEXT NOT NULL,
                language TEXT NOT NULL,
                age INTEGER,
                sex TEXT NOT NULL,
                raw_text TEXT NOT NULL,
                overall_summary TEXT NOT NULL,
                marker_count INTEGER NOT NULL DEFAULT 0,
                abnormal_count INTEGER NOT NULL DEFAULT 0,
                analysis_json TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS marker_measurements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                report_id INTEGER NOT NULL,
                patient_id TEXT NOT NULL,
                marker_code TEXT NOT NULL,
                display_name TEXT NOT NULL,
                raw_value TEXT NOT NULL,
                numeric_value REAL,
                evaluated_value REAL,
                evaluated_unit TEXT,
                status TEXT NOT NULL,
                reference_min REAL,
                reference_max REAL,
                report_date TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (report_id) REFERENCES reports(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_reports_patient_date
                ON reports (patient_id, report_date DESC, id DESC);

            CREATE INDEX IF NOT EXISTS idx_markers_patient_code
                ON marker_measurements (patient_id, marker_code, report_date ASC, report_id ASC);
            """
        )
    return resolved


def check_db_ready(db_path: Optional[Path] = None) -> bool:
    """Verify SQLite database is reachable and initialized."""
    try:
        with _get_connection(db_path) as conn:
            conn.execute("SELECT 1 FROM reports LIMIT 1;")
        return True
    except sqlite3.Error:
        return False


def save_report(
    raw_text: str,
    analysis: ReportAnalysisResponse,
    db_path: Optional[Path] = None,
) -> ReportAnalysisResponse:
    """Persist an analyzed report and its extracted biomarkers to SQLite."""
    init_db(db_path)
    abnormal_count = sum(
        1 for m in analysis.markers if m.status in ("low", "high", "borderline")
    )

    with _get_connection(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO reports (
                patient_id, title, report_type, report_date, created_at, language,
                age, sex, raw_text, overall_summary, marker_count, abnormal_count, analysis_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                analysis.patient_id,
                analysis.title,
                analysis.report_type,
                analysis.report_date,
                analysis.created_at,
                analysis.language,
                analysis.patient_context.age,
                analysis.patient_context.sex,
                raw_text,
                analysis.overall_summary,
                len(analysis.markers),
                abnormal_count,
                analysis.model_dump_json(),
            ),
        )
        report_id = int(cursor.lastrowid)
        updated = analysis.model_copy(update={"report_id": report_id})
        conn.execute(
            "UPDATE reports SET analysis_json = ? WHERE id = ?",
            (updated.model_dump_json(), report_id),
        )

        for marker in updated.markers:
            conn.execute(
                """
                INSERT INTO marker_measurements (
                    report_id, patient_id, marker_code, display_name, raw_value,
                    numeric_value, evaluated_value, evaluated_unit, status,
                    reference_min, reference_max, report_date, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    report_id,
                    updated.patient_id,
                    marker.code,
                    marker.display_name,
                    marker.raw_value,
                    marker.numeric_value,
                    marker.evaluated_value,
                    marker.evaluated_unit,
                    marker.status,
                    marker.reference_min,
                    marker.reference_max,
                    updated.report_date,
                    updated.created_at,
                ),
            )
        return updated


def _row_to_summary(row: sqlite3.Row) -> SavedReportSummary:
    return SavedReportSummary(
        report_id=row["id"],
        title=row["title"],
        patient_id=row["patient_id"],
        report_type=row["report_type"],
        report_date=row["report_date"],
        created_at=row["created_at"],
        language=row["language"],
        marker_count=row["marker_count"],
        abnormal_count=row["abnormal_count"],
        overall_summary=row["overall_summary"],
    )


def list_reports(
    patient_id: Optional[str] = None,
    limit: int = 50,
    db_path: Optional[Path] = None,
) -> list[SavedReportSummary]:
    """List saved reports ordered newest-first."""
    init_db(db_path)
    with _get_connection(db_path) as conn:
        if patient_id:
            rows = conn.execute(
                """
                SELECT id, patient_id, title, report_type, report_date, created_at,
                       language, marker_count, abnormal_count, overall_summary
                FROM reports
                WHERE patient_id = ?
                ORDER BY report_date DESC, id DESC
                LIMIT ?
                """,
                (patient_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, patient_id, title, report_type, report_date, created_at,
                       language, marker_count, abnormal_count, overall_summary
                FROM reports
                ORDER BY report_date DESC, id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
    return [_row_to_summary(r) for r in rows]


def get_report(report_id: int, db_path: Optional[Path] = None) -> Optional[SavedReportDetail]:
    """Retrieve full detail of a saved report by ID."""
    init_db(db_path)
    with _get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT id, raw_text, analysis_json FROM reports WHERE id = ?",
            (report_id,),
        ).fetchone()
    if row is None:
        return None
    analysis = ReportAnalysisResponse.model_validate_json(row["analysis_json"])
    return SavedReportDetail(
        report_id=row["id"],
        raw_text=row["raw_text"],
        analysis=analysis,
    )


def delete_report(report_id: int, db_path: Optional[Path] = None) -> bool:
    """Delete a saved report and cascade its marker measurements."""
    init_db(db_path)
    with _get_connection(db_path) as conn:
        cursor = conn.execute("DELETE FROM reports WHERE id = ?", (report_id,))
        return cursor.rowcount > 0


def get_marker_trend(
    marker_code: str,
    patient_id: str = "default",
    language: LanguageType = "ar",
    db_path: Optional[Path] = None,
) -> MarkerTrendResponse:
    """Return chronological measurements for a given biomarker and patient."""
    init_db(db_path)
    canonical = resolve_marker_code(marker_code) or marker_code.strip().upper()
    kb = LAB_MARKERS.get(canonical)
    if kb:
        display_name = f"{kb.arabic_name} ({kb.code})" if language == "ar" else f"{kb.english_name} ({kb.code})"
    else:
        display_name = canonical

    with _get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT mm.report_id, r.title AS report_title, mm.report_date, mm.created_at,
                   mm.raw_value, mm.numeric_value, mm.evaluated_value, mm.evaluated_unit,
                   mm.status, mm.reference_min, mm.reference_max
            FROM marker_measurements mm
            JOIN reports r ON r.id = mm.report_id
            WHERE mm.patient_id = ? AND UPPER(mm.marker_code) = ?
            ORDER BY mm.report_date ASC, mm.report_id ASC
            """,
            (patient_id, canonical.upper()),
        ).fetchall()

    points = [
        MarkerTrendPoint(
            report_id=row["report_id"],
            report_title=row["report_title"],
            report_date=row["report_date"],
            created_at=row["created_at"],
            raw_value=row["raw_value"],
            numeric_value=row["numeric_value"],
            evaluated_value=row["evaluated_value"],
            evaluated_unit=row["evaluated_unit"],
            status=row["status"],
            reference_min=row["reference_min"],
            reference_max=row["reference_max"],
        )
        for row in rows
    ]

    numeric_points = [p for p in points if p.evaluated_value is not None]
    if not points:
        trend_summary = (
            "لا توجد قراءات مسجلة لهذا المؤشر في السجل حتى الآن."
            if language == "ar"
            else "No historical readings recorded for this marker yet."
        )
    elif len(numeric_points) < 2:
        p0 = points[-1]
        trend_summary = (
            f"تتوفر قراءة واحدة مسجلة ({p0.raw_value} {p0.evaluated_unit or ''})."
            if language == "ar"
            else f"One reading recorded ({p0.raw_value} {p0.evaluated_unit or ''})."
        )
    else:
        first_val = numeric_points[0].evaluated_value or 0.0
        last_val = numeric_points[-1].evaluated_value or 0.0
        delta = last_val - first_val
        unit = numeric_points[-1].evaluated_unit or ""
        if abs(delta) < 1e-6:
            trend_summary = (
                f"القيمة مستقرة عبر {len(numeric_points)} قراءات عند {last_val:g} {unit}."
                if language == "ar"
                else f"Stable across {len(numeric_points)} readings at {last_val:g} {unit}."
            )
        elif delta > 0:
            trend_summary = (
                f"اتجاه تصاعدي بمقدار +{delta:.2f} {unit} عبر {len(numeric_points)} قراءات (من {first_val:g} إلى {last_val:g})."
                if language == "ar"
                else f"Upward trend of +{delta:.2f} {unit} across {len(numeric_points)} readings ({first_val:g} → {last_val:g})."
            )
        else:
            trend_summary = (
                f"اتجاه تنازلي بمقدار {delta:.2f} {unit} عبر {len(numeric_points)} قراءات (من {first_val:g} إلى {last_val:g})."
                if language == "ar"
                else f"Downward trend of {delta:.2f} {unit} across {len(numeric_points)} readings ({first_val:g} → {last_val:g})."
            )

    return MarkerTrendResponse(
        marker_code=canonical,
        display_name=display_name,
        patient_id=patient_id,
        language=language,
        medical_disclaimer=get_disclaimer(language),
        points=points,
        trend_summary=trend_summary,
    )


def compare_reports(
    previous_report_id: int,
    current_report_id: int,
    language: LanguageType = "ar",
    db_path: Optional[Path] = None,
) -> Optional[ReportComparisonResponse]:
    """Compare two stored reports across shared, improved, or newly appearing biomarkers."""
    prev_detail = get_report(previous_report_id, db_path=db_path)
    curr_detail = get_report(current_report_id, db_path=db_path)
    if prev_detail is None or curr_detail is None:
        return None

    prev_a = prev_detail.analysis
    curr_a = curr_detail.analysis

    prev_map = {m.code: m for m in prev_a.markers}
    curr_map = {m.code: m for m in curr_a.markers}
    all_codes = list(dict.fromkeys([*prev_map.keys(), *curr_map.keys()]))

    comparisons: list[MarkerComparisonItem] = []
    changed_count = 0

    for code in all_codes:
        pm = prev_map.get(code)
        cm = curr_map.get(code)
        display_name = (cm or pm).display_name  # type: ignore[union-attr]
        unit = (cm.evaluated_unit if cm else None) or (pm.evaluated_unit if pm else None)

        if pm is None and cm is not None:
            comparisons.append(
                MarkerComparisonItem(
                    code=code,
                    display_name=display_name,
                    current_value=cm.raw_value,
                    current_numeric=cm.evaluated_value,
                    current_status=cm.status,
                    unit=unit,
                    change_direction="new",
                    summary="مؤشر جديد غير موجود في التقرير السابق." if language == "ar" else "New marker not present in previous report.",
                )
            )
            continue

        if cm is None and pm is not None:
            comparisons.append(
                MarkerComparisonItem(
                    code=code,
                    display_name=display_name,
                    previous_value=pm.raw_value,
                    previous_numeric=pm.evaluated_value,
                    previous_status=pm.status,
                    unit=unit,
                    change_direction="missing",
                    summary="غير مكرر في التقرير الأحدث." if language == "ar" else "Not included in the newer report.",
                )
            )
            continue

        assert pm is not None and cm is not None
        delta: Optional[float] = None
        pct: Optional[float] = None
        direction: str = "unchanged"

        if pm.evaluated_value is not None and cm.evaluated_value is not None:
            delta = round(cm.evaluated_value - pm.evaluated_value, 4)
            if abs(pm.evaluated_value) > 1e-9:
                pct = round((delta / pm.evaluated_value) * 100.0, 2)
            if abs(delta) < 1e-6:
                direction = "unchanged"
            elif delta > 0:
                direction = "increased"
                changed_count += 1
            else:
                direction = "decreased"
                changed_count += 1

        if direction == "unchanged":
            summary = "ثابت دون تغيير رقمي." if language == "ar" else "Unchanged numerically."
        elif direction == "increased":
            pct_str = f" ({pct:+.1f}%)" if pct is not None else ""
            summary = (
                f"ارتفع بمقدار +{delta:.2f} {unit or ''}{pct_str}."
                if language == "ar"
                else f"Increased by +{delta:.2f} {unit or ''}{pct_str}."
            )
        else:
            pct_str = f" ({pct:+.1f}%)" if pct is not None else ""
            summary = (
                f"انخفض بمقدار {delta:.2f} {unit or ''}{pct_str}."
                if language == "ar"
                else f"Decreased by {delta:.2f} {unit or ''}{pct_str}."
            )

        comparisons.append(
            MarkerComparisonItem(
                code=code,
                display_name=display_name,
                previous_value=pm.raw_value,
                previous_numeric=pm.evaluated_value,
                previous_status=pm.status,
                current_value=cm.raw_value,
                current_numeric=cm.evaluated_value,
                current_status=cm.status,
                unit=unit,
                delta=delta,
                percent_change=pct,
                change_direction=direction,  # type: ignore[arg-type]
                summary=summary,
            )
        )

    prev_summary = SavedReportSummary(
        report_id=previous_report_id,
        title=prev_a.title,
        patient_id=prev_a.patient_id,
        report_type=prev_a.report_type,
        report_date=prev_a.report_date,
        created_at=prev_a.created_at,
        language=prev_a.language,
        marker_count=len(prev_a.markers),
        abnormal_count=sum(1 for m in prev_a.markers if m.status in ("low", "high", "borderline")),
        overall_summary=prev_a.overall_summary,
    )
    curr_summary = SavedReportSummary(
        report_id=current_report_id,
        title=curr_a.title,
        patient_id=curr_a.patient_id,
        report_type=curr_a.report_type,
        report_date=curr_a.report_date,
        created_at=curr_a.created_at,
        language=curr_a.language,
        marker_count=len(curr_a.markers),
        abnormal_count=sum(1 for m in curr_a.markers if m.status in ("low", "high", "borderline")),
        overall_summary=curr_a.overall_summary,
    )

    shared = sum(1 for c in comparisons if c.change_direction in ("increased", "decreased", "unchanged"))
    comp_summary = (
        f"تمت مقارنة {shared} مؤشراً مشتركاً بين التقريرين ({changed_count} مؤشرات تغيرت قيمتها)."
        if language == "ar"
        else f"Compared {shared} shared markers across the two reports ({changed_count} showed numeric change)."
    )

    return ReportComparisonResponse(
        patient_id=curr_a.patient_id,
        language=language,
        medical_disclaimer=get_disclaimer(language),
        previous_report=prev_summary,
        current_report=curr_summary,
        comparisons=comparisons,
        comparison_summary=comp_summary,
    )
