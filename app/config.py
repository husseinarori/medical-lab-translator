"""Configuration constants and runtime settings for Medical & Lab Report Translator."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

BASE_DIR: Path = Path(__file__).resolve().parent.parent
DATA_DIR: Path = BASE_DIR / "data"
DEFAULT_DB_PATH: Path = DATA_DIR / "medical_reports.db"

APP_NAME: str = "Medical & Lab Report Translator"
APP_VERSION: str = "1.0.0"
API_HOST: str = os.getenv("MEDICAL_TRANSLATOR_API_HOST", "127.0.0.1")
API_PORT: int = int(os.getenv("MEDICAL_TRANSLATOR_API_PORT", "8000"))

DEFAULT_LANGUAGE: Literal["ar", "en"] = "ar"
SUPPORTED_LANGUAGES: tuple[str, ...] = ("ar", "en")
MAX_UPLOAD_BYTES: int = 2 * 1024 * 1024  # 2 MB limit for uploaded text/lab reports
BORDERLINE_SPAN_RATIO: float = 0.10

MEDICAL_DISCLAIMER_AR: str = (
    "تنويه طبي هام: هذه الأداة مخصّصة لأغراض التوعية الصحية وتبسيط المصطلحات والرموز الطبية "
    "وتحضير الأسئلة المناسبة لمناقشتها مع الطبيب فقط. النتائج والتفسيرات الواردة هنا لا تُعدّ تشخيصاً "
    "طبياً ولا توصية علاجية، ولا تغني بأي حال عن استشارة الطبيب المختص وتقييمه السريري المباشر."
)

MEDICAL_DISCLAIMER_EN: str = (
    "Important Medical Disclaimer: This tool is designed solely for health literacy, simplifying "
    "medical and laboratory terminology, and helping prepare thoughtful questions for your doctor. "
    "It is NOT a medical diagnostic tool, does not replace clinical judgment, and must not be used "
    "as a substitute for consulting a qualified healthcare professional."
)


def get_db_path() -> Path:
    """Return the active SQLite database path, honoring env overrides for testing."""
    override = os.getenv("MEDICAL_TRANSLATOR_DB_PATH")
    if override:
        return Path(override)
    return DEFAULT_DB_PATH


def get_disclaimer(language: Literal["ar", "en"] = "ar") -> str:
    """Return the mandatory medical disclaimer in the requested language."""
    return MEDICAL_DISCLAIMER_AR if language == "ar" else MEDICAL_DISCLAIMER_EN
