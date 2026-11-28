"""Safe, resilient extraction and normalization of lab markers and clinical terms."""

from __future__ import annotations

import json
import re
from typing import Optional

from app.models import (
    ParsedClinicalTerm,
    ParsedMarker,
    ParsedReport,
    ReportType,
    SexType,
)
from app.reference_knowledge import CLINICAL_TERMS, resolve_marker_code

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

_METADATA_KEYS = {
    "age", "sex", "gender", "patient", "patient name", "name", "id", "patient id",
    "mrn", "dob", "date", "report date", "sample date", "collected", "reported",
    "doctor", "physician", "lab", "laboratory", "hospital", "clinic", "phone",
    "impression", "findings", "conclusion", "clinical history", "history",
    "indication", "technique", "comparison", "comment", "comments", "note", "notes",
    "test", "test name", "analyte", "parameter", "result", "value", "unit", "units",
    "reference", "reference range", "ref range", "normal range", "flag", "status",
    "العمر", "السن", "الجنس", "النوع", "التاريخ", "تاريخ التقرير", "المريض", "اسم المريض",
    "الطبيب", "المختبر", "التوصية", "النتيجة", "الملاحظات",
}

_QUALITATIVE_WORDS = {
    "positive", "negative", "non-reactive", "nonreactive", "reactive",
    "normal", "abnormal", "trace", "equivocal", "indeterminate",
    "present", "absent", "nil", "none", "detected", "not detected",
    "mild", "moderate", "severe", "سلبي", "إيجابي", "ايجابي", "طبيعي", "غير طبيعي",
}

_QUALITATIVE_PATTERN = re.compile(
    r"^(non[-\s]?reactive|not\s+detected|positive|negative|reactive|normal|abnormal|"
    r"trace|equivocal|indeterminate|present|absent|nil|none|detected|mild|moderate|severe|"
    r"سلبي|إيجابي|ايجابي|طبيعي|غير\s+طبيعي)\b",
    re.IGNORECASE,
)

# Matches e.g.:
#   WBC: 12.4 10^9/L (4.0 - 11.0) [High]
#   Hemoglobin (HGB) = 10.8 g/dL 12.0-15.5 L
#   CRP: < 5.0 mg/L (Ref: < 5.0)
#   GLU    118 mg/dL   (70 - 99)   H
_STRUCTURED_LINE_RE = re.compile(
    r"^\s*(?:[-*•]\s*)?(?P<name>[A-Za-z\u0600-\u06FF][A-Za-z0-9\u0600-\u06FF\s/\-\.\(\)\+%]{1,65}?)"
    r"(?:\s*[:=\t]\s*|\s{2,}|\s+(?=(?:[<>≤≥]=?\s*)?\d))"
    r"(?P<rest>.+?)\s*$"
)

_NUM_VALUE_RE = re.compile(
    r"^(?P<cmp>[<>≤≥]=?)?\s*(?P<num>\d+(?:\.\d+)?)\b(?:\s*(?P<unit>(?:10\s*[\^\*]\s*\d+\s*/\s*[A-Za-zµμ0-9]+|[A-Za-zµμ%][A-Za-z0-9µμ/\^\.\-%\*]*)))?"
)

_REF_RANGE_RE = re.compile(
    r"(?:\(|\[|ref(?:erence)?(?:\s*range)?\s*[:=]?\s*)?"
    r"(?P<low>\d+(?:\.\d+)?)\s*(?:-|–|to|~)\s*(?P<high>\d+(?:\.\d+)?)"
    r"(?:\s*[A-Za-zµμ%/\^0-9]+)?(?:\)|\])?",
    re.IGNORECASE,
)

_REF_UPPER_RE = re.compile(
    r"(?:\(|\[|ref(?:erence)?(?:\s*range)?\s*[:=]?\s*)\s*(?:<|<=|≤|up to)\s*(?P<high>\d+(?:\.\d+)?)",
    re.IGNORECASE,
)

_REF_LOWER_RE = re.compile(
    r"(?:\(|\[|ref(?:erence)?(?:\s*range)?\s*[:=]?\s*)\s*(?:>|>=|≥)\s*(?P<low>\d+(?:\.\d+)?)",
    re.IGNORECASE,
)

_FLAG_RE = re.compile(r"\b(HIGH|LOW|NORMAL|BORDERLINE|ABNORMAL|CRITICAL|H|L)\b(?:\s*[\]\)]|$)", re.IGNORECASE)

_AGE_RE = re.compile(
    r"(?:age(?:/sex)?\s*[:=]?\s*(?P<age1>\d{1,3})|(?P<age2>\d{1,3})\s*(?:y/?o|yrs?|years?\s*old)|(?:العمر|السن)\s*[:=]?\s*(?P<age3>\d{1,3}))",
    re.IGNORECASE,
)

_SEX_MALE_RE = re.compile(r"\b(?:sex|gender)\s*[:=]?\s*(?:m|male)\b|\b\d{1,3}\s*/\s*m\b|\b(?:male|man|gentleman)\b|(?:الجنس|النوع)\s*[:=]?\s*ذكر", re.IGNORECASE)
_SEX_FEMALE_RE = re.compile(r"\b(?:sex|gender)\s*[:=]?\s*(?:f|female)\b|\b\d{1,3}\s*/\s*f\b|\b(?:female|woman)\b|(?:الجنس|النوع)\s*[:=]?\s*أنثى", re.IGNORECASE)
_DATE_RE = re.compile(r"(?:report\s*date|sample\s*date|date|التاريخ)\s*[:=]?\s*(\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/]\d{1,2}[-/]\d{4})", re.IGNORECASE)

_COMPILED_TERM_PATTERNS: list[tuple[str, str, list[re.Pattern[str]]]] = [
    (
        key,
        entry.category,
        [re.compile(pattern, re.IGNORECASE) for pattern in entry.patterns],
    )
    for key, entry in CLINICAL_TERMS.items()
]


def sanitize_text(raw_text: str) -> str:
    """Strip unsafe control characters and normalize line endings."""
    cleaned = _CONTROL_CHARS_RE.sub("", raw_text)
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = cleaned.replace("≤", "<=").replace("≥", ">=")
    return cleaned.strip()


def _extract_demographics(text: str) -> tuple[Optional[int], Optional[SexType], Optional[str]]:
    age: Optional[int] = None
    sex: Optional[SexType] = None
    report_date: Optional[str] = None

    age_match = _AGE_RE.search(text)
    if age_match:
        raw_age = age_match.group("age1") or age_match.group("age2") or age_match.group("age3")
        if raw_age:
            parsed_age = int(raw_age)
            if 0 <= parsed_age <= 120:
                age = parsed_age

    if _SEX_FEMALE_RE.search(text):
        sex = "female"
    elif _SEX_MALE_RE.search(text):
        sex = "male"

    date_match = _DATE_RE.search(text)
    if date_match:
        report_date = date_match.group(1).replace("/", "-")

    return age, sex, report_date


def _parse_reference_from_tail(tail: str) -> tuple[Optional[float], Optional[float], Optional[str]]:
    """Extract reference interval from the remainder of a lab line."""
    # Ignore leading unit token before looking for reference bounds
    range_match = _REF_RANGE_RE.search(tail)
    if range_match:
        low = float(range_match.group("low"))
        high = float(range_match.group("high"))
        if low <= high:
            return low, high, f"{low:g} - {high:g}"

    upper_match = _REF_UPPER_RE.search(tail)
    if upper_match:
        high = float(upper_match.group("high"))
        return 0.0, high, f"< {high:g}"

    lower_match = _REF_LOWER_RE.search(tail)
    if lower_match:
        low = float(lower_match.group("low"))
        return low, None, f">= {low:g}"

    return None, None, None


def _clean_unit(raw_unit: Optional[str]) -> Optional[str]:
    if not raw_unit:
        return None
    unit = raw_unit.strip("[](),.;:")
    if not unit:
        return None
    # Avoid treating flag tokens or words like "Ref" or "Normal" as units
    if unit.lower() in {"h", "l", "high", "low", "normal", "ref", "range", "to", "borderline"}:
        return None
    return unit


def _parse_csv_line(line: str, line_number: int) -> Optional[ParsedMarker]:
    """Handle comma-separated or pipe-separated lab rows: Test, Value, Unit, RefRange."""
    sep = "|" if "|" in line else ","
    parts = [p.strip() for p in line.split(sep)]
    if len(parts) < 2 or len(parts) > 6:
        return None

    name = parts[0]
    if not name or name.lower() in _METADATA_KEYS:
        return None

    code = resolve_marker_code(name)
    val_part = parts[1]
    num_match = _NUM_VALUE_RE.match(val_part)
    qual_match = _QUALITATIVE_PATTERN.match(val_part)
    if not num_match and not qual_match:
        return None

    unit: Optional[str] = None
    ref_min: Optional[float] = None
    ref_max: Optional[float] = None
    ref_text: Optional[str] = None
    flag: Optional[str] = None

    if num_match:
        cmp_op = num_match.group("cmp") or ""
        numeric_value = float(num_match.group("num"))
        raw_value = f"{cmp_op}{num_match.group('num')}".strip()
        unit = _clean_unit(num_match.group("unit"))
        qualitative_value = None
    else:
        numeric_value = None
        raw_value = qual_match.group(1) if qual_match else val_part
        qualitative_value = raw_value

    for extra in parts[2:]:
        if not extra:
            continue
        r_min, r_max, r_txt = _parse_reference_from_tail(extra)
        if r_txt is not None and ref_text is None:
            ref_min, ref_max, ref_text = r_min, r_max, r_txt
            continue
        flag_m = _FLAG_RE.search(extra)
        if flag_m and flag is None:
            flag = flag_m.group(1).upper()
            continue
        if unit is None:
            candidate_unit = _clean_unit(extra)
            if candidate_unit and not candidate_unit[0].isdigit():
                unit = candidate_unit

    return ParsedMarker(
        raw_name=name,
        normalized_code=code,
        raw_value=raw_value,
        numeric_value=numeric_value,
        unit=unit,
        qualitative_value=qualitative_value,
        report_ref_min=ref_min,
        report_ref_max=ref_max,
        report_ref_text=ref_text,
        flag_from_report=flag,
        line_number=line_number,
        raw_line=line,
    )


def _parse_structured_line(line: str, line_number: int) -> Optional[ParsedMarker]:
    """Parse a single lab result line into a ParsedMarker if applicable."""
    if "," in line or "|" in line:
        csv_marker = _parse_csv_line(line, line_number)
        if csv_marker is not None:
            return csv_marker

    match = _STRUCTURED_LINE_RE.match(line)
    if not match:
        return None

    raw_name = match.group("name").strip(" :-•*")
    if not raw_name or raw_name.lower() in _METADATA_KEYS:
        return None
    # Skip numbered radiology list headers like "1. Liver" or long prose sentences
    if len(raw_name.split()) > 6 or raw_name[0].isdigit():
        return None

    rest = match.group("rest").strip()
    code = resolve_marker_code(raw_name)

    num_match = _NUM_VALUE_RE.match(rest)
    if num_match:
        cmp_op = num_match.group("cmp") or ""
        num_str = num_match.group("num")
        numeric_value = float(num_str)
        raw_value = f"{cmp_op}{num_str}".strip()
        unit = _clean_unit(num_match.group("unit"))

        tail = rest[num_match.end():].strip()
        # Handle separated unit like "12.4   10^9/L   (4.0-11.0)"
        if unit is None and tail:
            unit_token_match = re.match(
                r"^(?P<unit>(?:10\s*[\^\*]\s*\d+\s*/\s*[A-Za-zµμ0-9]+|[A-Za-zµμ%][A-Za-z0-9µμ/\^\.\-%\*]*))\b",
                tail,
            )
            if unit_token_match:
                candidate = _clean_unit(unit_token_match.group("unit"))
                if candidate and candidate.lower() not in {"to", "ref", "reference"}:
                    unit = candidate
                    tail = tail[unit_token_match.end():].strip()

        ref_min, ref_max, ref_text = _parse_reference_from_tail(tail)
        flag_m = _FLAG_RE.search(tail)
        flag = flag_m.group(1).upper() if flag_m else None

        # Guard against parsing prose lines like "Follow up 6 months" unless known marker
        if code is None and unit is None and ref_text is None and ":" not in line and "=" not in line:
            return None

        return ParsedMarker(
            raw_name=raw_name,
            normalized_code=code,
            raw_value=raw_value,
            numeric_value=numeric_value,
            unit=unit,
            report_ref_min=ref_min,
            report_ref_max=ref_max,
            report_ref_text=ref_text,
            flag_from_report=flag,
            line_number=line_number,
            raw_line=line,
        )

    qual_match = _QUALITATIVE_PATTERN.match(rest)
    if qual_match:
        qual_val = qual_match.group(1).strip()
        # Only accept qualitative lines with explicit separator (: or =) or known marker
        if ":" in line or "=" in line or code is not None:
            return ParsedMarker(
                raw_name=raw_name,
                normalized_code=code,
                raw_value=qual_val,
                numeric_value=None,
                qualitative_value=qual_val,
                line_number=line_number,
                raw_line=line,
            )

    return None


def _try_parse_json_report(text: str) -> Optional[list[ParsedMarker]]:
    """Support JSON-formatted lab payloads when uploaded or pasted."""
    stripped = text.strip()
    if not (stripped.startswith("{") or stripped.startswith("[")):
        return None
    try:
        payload = json.loads(stripped)
    except json.JSONDecodeError:
        return None

    items: list[tuple[str, object]] = []
    if isinstance(payload, dict):
        if isinstance(payload.get("markers"), list):
            for idx, entry in enumerate(payload["markers"], start=1):
                if isinstance(entry, dict) and entry.get("name") and entry.get("value") is not None:
                    name = str(entry["name"])
                    val = entry["value"]
                    unit = str(entry["unit"]) if entry.get("unit") else None
                    ref_min = float(entry["ref_min"]) if entry.get("ref_min") is not None else None
                    ref_max = float(entry["ref_max"]) if entry.get("ref_max") is not None else None
                    items.append((name, (val, unit, ref_min, ref_max, idx)))
        else:
            for idx, (k, v) in enumerate(payload.items(), start=1):
                if str(k).lower() not in _METADATA_KEYS:
                    items.append((str(k), (v, None, None, None, idx)))
    elif isinstance(payload, list):
        for idx, entry in enumerate(payload, start=1):
            if isinstance(entry, dict) and entry.get("name") and entry.get("value") is not None:
                items.append(
                    (
                        str(entry["name"]),
                        (
                            entry["value"],
                            str(entry["unit"]) if entry.get("unit") else None,
                            float(entry["ref_min"]) if entry.get("ref_min") is not None else None,
                            float(entry["ref_max"]) if entry.get("ref_max") is not None else None,
                            idx,
                        ),
                    )
                )

    markers: list[ParsedMarker] = []
    for name, info in items:
        val, unit, ref_min, ref_max, idx = info  # type: ignore[misc]
        code = resolve_marker_code(name)
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            markers.append(
                ParsedMarker(
                    raw_name=name,
                    normalized_code=code,
                    raw_value=str(val),
                    numeric_value=float(val),
                    unit=unit,
                    report_ref_min=ref_min,
                    report_ref_max=ref_max,
                    report_ref_text=f"{ref_min:g} - {ref_max:g}" if ref_min is not None and ref_max is not None else None,
                    line_number=idx,
                    raw_line=f"{name}: {val} {unit or ''}".strip(),
                )
            )
        elif isinstance(val, str):
            line = f"{name}: {val} {unit or ''}".strip()
            parsed = _parse_structured_line(line, idx)
            if parsed:
                markers.append(parsed)
    return markers if markers else None


def _extract_clinical_terms(lines: list[str]) -> list[ParsedClinicalTerm]:
    """Scan lines for radiology, Latin, and clinical abbreviations."""
    seen_keys: set[str] = set()
    found: list[ParsedClinicalTerm] = []

    for line_num, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        for key, category, compiled_patterns in _COMPILED_TERM_PATTERNS:
            if key in seen_keys:
                continue
            for pat in compiled_patterns:
                m = pat.search(line)
                if m:
                    seen_keys.add(key)
                    found.append(
                        ParsedClinicalTerm(
                            matched_text=m.group(0),
                            canonical_key=key,
                            category=category,
                            line_number=line_num,
                            context_excerpt=line.strip()[:180],
                        )
                    )
                    break
    return found


def _infer_report_type(markers: list[ParsedMarker], terms: list[ParsedClinicalTerm]) -> ReportType:
    has_markers = len(markers) > 0
    has_radiology = any(t.category.startswith("radiology") for t in terms)
    has_terms = len(terms) > 0

    if has_markers and has_terms:
        return "mixed"
    if has_markers:
        return "lab"
    if has_radiology:
        return "radiology"
    return "clinical"


def parse_report(raw_text: str) -> ParsedReport:
    """Parse raw medical/lab text into normalized markers and clinical terms."""
    cleaned = sanitize_text(raw_text)
    age, sex, report_date = _extract_demographics(cleaned)
    lines = cleaned.split("\n")

    markers: list[ParsedMarker] = []
    unrecognized_lines: list[str] = []

    json_markers = _try_parse_json_report(cleaned)
    if json_markers is not None:
        markers = json_markers
    else:
        for line_num, raw_line in enumerate(lines, start=1):
            stripped = raw_line.strip()
            if not stripped:
                continue
            # Check if metadata header line
            prefix = stripped.split(":", 1)[0].split("=", 1)[0].strip().lower()
            if prefix in _METADATA_KEYS:
                continue

            parsed = _parse_structured_line(stripped, line_num)
            if parsed is not None:
                markers.append(parsed)
                continue

            # Track lines that look like structured key-value lab entries we couldn't parse
            if (":" in stripped or "=" in stripped) and not any(
                pat.search(stripped) for _, _, pats in _COMPILED_TERM_PATTERNS for pat in pats
            ):
                if len(stripped) < 120:
                    unrecognized_lines.append(stripped)

    clinical_terms = _extract_clinical_terms(lines)
    report_type = _infer_report_type(markers, clinical_terms)

    return ParsedReport(
        raw_text=cleaned,
        report_type=report_type,
        markers=markers,
        clinical_terms=clinical_terms,
        unrecognized_lines=unrecognized_lines,
        detected_patient_age=age,
        detected_patient_sex=sex,
        detected_report_date=report_date,
    )
