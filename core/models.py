# -*- coding: utf-8 -*-
"""Shared data models and constants (Python 3.8+ / Windows 7 SP1 compatible)."""
from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Dict, List, Optional, Tuple
import uuid


# Duplex modes (mapped to SumatraPDF -print-settings tokens)
DUPLEX_SIMPLEX = "simplex"
DUPLEX_LONG = "duplexlong"
DUPLEX_SHORT = "duplexshort"

DUPLEX_LABELS = {
    DUPLEX_SIMPLEX: "وش واحد",
    DUPLEX_LONG: "وش وضهر",
    DUPLEX_SHORT: "وش وضهر (قصير)",
}

# Color modes (mapped to SumatraPDF -print-settings tokens)
COLOR_BW = "monochrome"
COLOR_COLOR = "color"

COLOR_LABELS = {
    COLOR_BW: "أبيض وأسود",
    COLOR_COLOR: "ألوان",
}

# Scaling modes (mapped to SumatraPDF -print-settings tokens)
SCALING_FIT = "fit"
SCALING_NOSCALE = "noscale"
SCALING_SHRINK = "shrink"

SCALING_LABELS = {
    SCALING_FIT: "ملاءمة الصفحة (Fit)",
    SCALING_NOSCALE: "الحجم الأصلي (No Scale)",
    SCALING_SHRINK: "تصغير فقط (Shrink)",
}

# Paper sizes (mapped to SumatraPDF 3.7+ -print-settings paper=<size>)
PAPER_DEFAULT = ""
PAPER_A4 = "A4"
PAPER_B5 = "B5"
PAPER_A5 = "A5"
PAPER_A3 = "A3"
PAPER_AUTO = "auto"

PAPER_SIZE_ORDER = (
    PAPER_DEFAULT,
    PAPER_A4,
    PAPER_B5,
    PAPER_A5,
    PAPER_A3,
    PAPER_AUTO,
)

PAPER_SIZE_LABELS = {
    PAPER_DEFAULT: "تلقائي",
    PAPER_A4: "A4",
    PAPER_B5: "B5",
    PAPER_A5: "A5",
    PAPER_A3: "A3",
    PAPER_AUTO: "تلقائي (مقاس الملف)",
}

_PAPER_CANONICAL_MAP = {
    "": PAPER_DEFAULT,
    "a4": PAPER_A4,
    "b5": PAPER_B5,
    "a5": PAPER_A5,
    "a3": PAPER_A3,
    "auto": PAPER_AUTO,
}


def normalize_paper_size(raw: object) -> str:
    """Normalize a paper size token (supports '', 'A4', 'B5', 'A5', 'A3', 'auto', or 'paper=auto')."""
    if raw is None:
        return PAPER_DEFAULT
    text = str(raw).strip()
    if not text:
        return PAPER_DEFAULT
    lowered = text.lower()
    if lowered.startswith("paper="):
        lowered = lowered[6:].strip()
    return _PAPER_CANONICAL_MAP.get(lowered, PAPER_DEFAULT)


# N-Up / pages per sheet options (1 = normal, 2 = 2-Up side-by-side)
PAGES_PER_SHEET_1 = 1
PAGES_PER_SHEET_2 = 2

PAGES_PER_SHEET_ORDER = (
    PAGES_PER_SHEET_1,
    PAGES_PER_SHEET_2,
)

PAGES_PER_SHEET_LABELS = {
    PAGES_PER_SHEET_1: "1 صفحة",
    PAGES_PER_SHEET_2: "2 في 1",
}


def normalize_pages_per_sheet(raw: object) -> int:
    """Normalize pages_per_sheet into 1 (normal) or 2 (2-Up)."""
    try:
        val = int(raw)  # type: ignore
    except (TypeError, ValueError):
        return PAGES_PER_SHEET_1
    return PAGES_PER_SHEET_2 if val == 2 else PAGES_PER_SHEET_1


# Job statuses (Arabic UI display)
STATUS_WAITING = "في الانتظار"
STATUS_CONVERTING = "جاري التحويل"
STATUS_OPTIMIZING = "جاري التبسيط"
STATUS_PRINTING = "جاري الطباعة"
STATUS_DONE = "تم"
STATUS_ERROR = "خطأ"
STATUS_CANCELLED = "ملغي"

# Special value meaning automatic multi-printer load balancing
AUTO_PRINTER = "__AUTO__"
AUTO_PRINTER_LABEL = "توزيع تلقائي"

# Preset target printer groups
TARGET_GROUP_BW = "bw"
TARGET_GROUP_COLOR = "color"
TARGET_GROUP_MANUAL = "manual"

TARGET_GROUP_LABELS = {
    TARGET_GROUP_BW: "طابعات الأبيض والأسود",
    TARGET_GROUP_COLOR: "طابعات الألوان",
    TARGET_GROUP_MANUAL: "الطابعات المختارة يدوياً",
}

SUPPORTED_EXTENSIONS = (".pdf", ".docx", ".jpg", ".jpeg", ".png")
IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png")

# Dispatch task roles (used when auto-splitting cover page vs body pages)
TASK_ROLE_FULL = "full"
TASK_ROLE_COVER = "cover"
TASK_ROLE_BODY = "body"

# Translation table normalizing Arabic-Indic digits, Arabic comma, and unicode dashes
_PAGE_RANGE_TRANSLATION = str.maketrans(
    {
        "\u0660": "0",
        "\u0661": "1",
        "\u0662": "2",
        "\u0663": "3",
        "\u0664": "4",
        "\u0665": "5",
        "\u0666": "6",
        "\u0667": "7",
        "\u0668": "8",
        "\u0669": "9",
        "\u06F0": "0",
        "\u06F1": "1",
        "\u06F2": "2",
        "\u06F3": "3",
        "\u06F4": "4",
        "\u06F5": "5",
        "\u06F6": "6",
        "\u06F7": "7",
        "\u06F8": "8",
        "\u06F9": "9",
        "\u060C": ",",  # Arabic comma
        "\u2013": "-",  # En dash
        "\u2014": "-",  # Em dash
    }
)
_ALLOWED_RANGE_CHARS_RE = re.compile(r"^[0-9,\-\s]+$")


def normalize_page_range(raw: str) -> str:
    """Normalize Arabic digits/punctuation and remove extra spaces in a page range."""
    if not raw:
        return ""
    text = str(raw).translate(_PAGE_RANGE_TRANSLATION).strip()
    if not text:
        return ""
    # Remove spaces around commas and hyphens
    text = re.sub(r"\s*,\s*", ",", text)
    text = re.sub(r"\s*-\s*", "-", text)
    return text


def validate_page_range(
    raw: str,
    max_pages: Optional[int] = None,
) -> Tuple[bool, str, str]:
    """Validate and normalize a page_range string for SumatraPDF -print-settings.

    Supported formats:
        "" (empty = all pages), "5", "1-36", "1-5,10-12", "1,3,5-8".

    Returns:
        Tuple of (is_valid, normalized_range, arabic_error_message).
    """
    normalized = normalize_page_range(raw)
    if not normalized:
        return True, "", ""

    if not _ALLOWED_RANGE_CHARS_RE.match(normalized):
        return (
            False,
            normalized,
            "نطاق الصفحات يحتوي على رموز غير صالحة. استخدم الأرقام والشرطة والفاصلة فقط (مثال: 1-36 أو 1-5,10-12).",
        )

    parts = normalized.split(",")
    cleaned_parts: List[str] = []

    for part in parts:
        if not part:
            return (
                False,
                normalized,
                "نطاق الصفحات يحتوي على فاصلة فارغة أو غير مكتملة (مثال صحيح: 1-5,10-12).",
            )
        if "-" in part:
            bounds = part.split("-")
            if len(bounds) != 2 or not bounds[0].isdigit() or not bounds[1].isdigit():
                return (
                    False,
                    normalized,
                    "صيغة النطاق غير صحيحة ({0}). الصيغة الصحيحة مثل: 1-36.".format(part),
                )
            start = int(bounds[0])
            end = int(bounds[1])
            if start < 1 or end < 1:
                return (
                    False,
                    normalized,
                    "رقم الصفحة يجب أن يبدأ من 1 فأكثر ({0}).".format(part),
                )
            if start > end:
                return (
                    False,
                    normalized,
                    "نطاق الصفحات معكوس ({0}): يجب أن تكون البداية أصغر من أو تساوي النهاية.".format(
                        part
                    ),
                )
            if max_pages is not None and max_pages > 0 and start > max_pages:
                return (
                    False,
                    normalized,
                    "بداية النطاق ({0}) أكبر من إجمالي صفحات الملف ({1}).".format(
                        start, max_pages
                    ),
                )
            cleaned_parts.append("{0}-{1}".format(start, end))
        else:
            if not part.isdigit():
                return (
                    False,
                    normalized,
                    "رقم الصفحة غير صالح ({0}).".format(part),
                )
            page_num = int(part)
            if page_num < 1:
                return (
                    False,
                    normalized,
                    "رقم الصفحة يجب أن يكون 1 أو أكثر ({0}).".format(part),
                )
            if max_pages is not None and max_pages > 0 and page_num > max_pages:
                return (
                    False,
                    normalized,
                    "رقم الصفحة ({0}) أكبر من إجمالي صفحات الملف ({1}).".format(
                        page_num, max_pages
                    ),
                )
            cleaned_parts.append(str(page_num))

    return True, ",".join(cleaned_parts), ""


def expand_page_range(raw: str, total_pages: int) -> List[int]:
    """Expand a valid page_range into a sorted unique list of 1-based page numbers."""
    ok, normalized, _err = validate_page_range(raw)
    if not ok or not normalized:
        return list(range(1, max(1, int(total_pages)) + 1))

    limit = max(1, int(total_pages))
    selected = set()
    for part in normalized.split(","):
        if "-" in part:
            start_s, end_s = part.split("-", 1)
            start = max(1, int(start_s))
            end = min(limit, int(end_s))
            if start <= end:
                for p in range(start, end + 1):
                    selected.add(p)
        else:
            p = int(part)
            if 1 <= p <= limit:
                selected.add(p)

    return sorted(selected)


def count_pages_in_range(raw: str, total_pages: int) -> int:
    """Count effective pages to print given a page_range and total document pages."""
    limit = max(1, int(total_pages))
    ok, normalized, _err = validate_page_range(raw)
    if not ok or not normalized:
        return limit
    pages = expand_page_range(normalized, limit)
    return len(pages) if pages else limit


def _format_page_list(pages: List[int]) -> str:
    """Compact a sorted list of 1-based page numbers into SumatraPDF range syntax."""
    if not pages:
        return ""
    ranges: List[str] = []
    start = pages[0]
    prev = pages[0]
    for p in pages[1:]:
        if p == prev + 1:
            prev = p
        else:
            ranges.append(str(start) if start == prev else "{0}-{1}".format(start, prev))
            start = p
            prev = p
    ranges.append(str(start) if start == prev else "{0}-{1}".format(start, prev))
    return ",".join(ranges)


def shift_page_range_for_body(
    raw: str,
    total_pages: int,
) -> Tuple[bool, str, int]:
    """Analyze a custom page_range for Auto-Split Color Cover (page 1 vs pages 2..end).

    Returns:
        (includes_page_1, shifted_body_range, body_page_count)
        - Empty range (""): (True, "", max(0, total_pages - 1))
        - "1-36" (100p): (True, "1-35", 35) -> page 1 on cover + original pages 2-36 on body
        - "1-5,10-12": (True, "1-4,9-11", 7)
        - "10-36": (False, "", 27) -> page 1 excluded; caller prints normally without cover split
        - "1": (True, "", 0) -> only color cover prints
    """
    limit = max(1, int(total_pages))
    ok, normalized, _err = validate_page_range(raw)
    if not ok or not normalized:
        return True, "", max(0, limit - 1)

    selected = expand_page_range(normalized, limit)
    includes_page_1 = 1 in selected
    body_original_pages = [p for p in selected if p >= 2]
    if not includes_page_1:
        return False, normalized, len(body_original_pages)

    if not body_original_pages:
        return True, "", 0

    # In body_pdf, original page 2 is page 1, so shift each page index by -1
    shifted = [p - 1 for p in body_original_pages]
    # If all remaining pages 2..limit are selected, leave body_range empty (full body_pdf)
    if len(shifted) == max(0, limit - 1):
        return True, "", len(shifted)
    return True, _format_page_list(shifted), len(shifted)


@dataclass
class PrinterInfo:
    """Represents a Windows printer and its live spooler health."""

    name: str
    is_healthy: bool = True
    is_offline: bool = False
    has_error: bool = False
    is_default: bool = False
    status_code: int = 0
    attributes: int = 0
    jobs_in_queue: int = 0
    status_text: str = "جاهزة (متصلة)"
    driver_name: str = ""
    port_name: str = ""


@dataclass
class PresetConfig:
    """Represents a one-click Arabic printing preset."""

    id: str
    name: str
    duplex: str = DUPLEX_LONG
    color: str = COLOR_BW
    copies: int = 1
    target_group: str = TARGET_GROUP_BW
    scaling: str = SCALING_FIT
    shortcut: str = ""
    paper_size: str = PAPER_DEFAULT
    pages_per_sheet: int = PAGES_PER_SHEET_1

    def to_dict(self) -> Dict[str, object]:
        return {
            "id": self.id,
            "name": self.name,
            "duplex": self.duplex,
            "color": self.color,
            "copies": int(self.copies),
            "target_group": self.target_group,
            "scaling": self.scaling,
            "shortcut": self.shortcut,
            "paper_size": normalize_paper_size(self.paper_size),
            "pages_per_sheet": normalize_pages_per_sheet(self.pages_per_sheet),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, object]) -> "PresetConfig":
        duplex = str(data.get("duplex", DUPLEX_LONG))
        if duplex not in DUPLEX_LABELS:
            duplex = DUPLEX_LONG
        color = str(data.get("color", COLOR_BW))
        if color not in COLOR_LABELS:
            color = COLOR_BW
        scaling = str(data.get("scaling", SCALING_FIT))
        if scaling not in SCALING_LABELS:
            scaling = SCALING_FIT
        target_group = str(data.get("target_group", TARGET_GROUP_BW))
        if target_group not in TARGET_GROUP_LABELS:
            target_group = TARGET_GROUP_BW
        try:
            copies = max(1, int(data.get("copies", 1)))
        except (TypeError, ValueError):
            copies = 1
        return cls(
            id=str(data.get("id") or uuid.uuid4().hex[:8]),
            name=str(data.get("name") or "إعداد مخصص"),
            duplex=duplex,
            color=color,
            copies=copies,
            target_group=target_group,
            scaling=scaling,
            shortcut=str(data.get("shortcut") or ""),
            paper_size=normalize_paper_size(data.get("paper_size", PAPER_DEFAULT)),
            pages_per_sheet=normalize_pages_per_sheet(
                data.get("pages_per_sheet", PAGES_PER_SHEET_1)
            ),
        )


@dataclass
class PrintJob:
    """Represents a single queued file to print."""

    file_path: str
    file_name: str
    file_type: str
    page_count: int = 0
    page_count_exact: bool = False
    copies: int = 1
    duplex: str = DUPLEX_LONG
    color: str = COLOR_BW
    scaling: str = SCALING_FIT
    assigned_printer: str = AUTO_PRINTER
    status: str = STATUS_WAITING
    error_message: str = ""
    temp_pdf_path: Optional[str] = None
    preset_id: str = ""
    split_color_cover: bool = False
    page_range: str = ""
    paper_size: str = PAPER_DEFAULT
    pages_per_sheet: int = PAGES_PER_SHEET_1
    n_up_rtl: bool = True
    range_baked_in_pdf: bool = False
    cover_pdf_path: Optional[str] = None
    body_pdf_path: Optional[str] = None
    job_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])

    @property
    def effective_page_count(self) -> int:
        """Number of output pages that will actually print per copy.

        Respects ``page_range`` and halves via ``ceil(pages / 2)`` when
        ``pages_per_sheet == 2`` so multi-printer load balancing is accurate.
        """
        base = self.page_count if self.page_count > 0 else 1
        selected_pages = count_pages_in_range(self.page_range, base)
        if normalize_pages_per_sheet(self.pages_per_sheet) == PAGES_PER_SHEET_2:
            return (selected_pages + 1) // 2
        return selected_pages

    @property
    def total_pages(self) -> int:
        """Total printed output page impressions (effective_page_count * copies)."""
        return self.effective_page_count * max(1, int(self.copies))

    @property
    def effective_pdf_path(self) -> str:
        """Return converted PDF path if available, else original path."""
        return self.temp_pdf_path if self.temp_pdf_path else self.file_path


@dataclass
class DispatchTask:
    """Represents a concrete print task sent to one specific printer."""

    job_id: str
    file_name: str
    pdf_path: str
    printer_name: str
    copies: int
    duplex: str
    color: str
    scaling: str
    page_count: int
    part_index: int = 1
    total_parts: int = 1
    task_role: str = TASK_ROLE_FULL
    collate: bool = True
    page_range: str = ""
    paper_size: str = PAPER_DEFAULT
    auto_bin: bool = False

    @property
    def total_pages(self) -> int:
        effective_pages = self.page_count if self.page_count > 0 else 1
        return effective_pages * max(1, int(self.copies))


@dataclass
class DispatchPlan:
    """Result of load-balancing queued jobs across selected printers."""

    tasks: List[DispatchTask] = field(default_factory=list)
    printer_loads: Dict[str, int] = field(default_factory=dict)
    printer_job_counts: Dict[str, int] = field(default_factory=dict)
    skipped_jobs: Dict[str, str] = field(default_factory=dict)


def reset_job_if_done(job: PrintJob) -> bool:
    """Reset a completed job back to STATUS_WAITING when edited by the operator.

    Returns True if the job status was changed from STATUS_DONE to STATUS_WAITING.
    """
    if job.status == STATUS_DONE:
        job.status = STATUS_WAITING
        job.error_message = ""
        return True
    return False


def requeue_jobs(
    jobs: List[PrintJob],
    selected_job_ids: Optional[List[str]] = None,
) -> List[PrintJob]:
    """Reset jobs back to STATUS_WAITING for immediate reprinting.

    - If ``selected_job_ids`` is non-empty: resets only the selected jobs.
    - Otherwise: resets all jobs with status in (STATUS_DONE, STATUS_CANCELLED, STATUS_ERROR).

    Returns the list of jobs that were reset.
    """
    reset_list: List[PrintJob] = []
    if selected_job_ids:
        target_ids = set(selected_job_ids)
        for job in jobs:
            if job.job_id in target_ids:
                job.status = STATUS_WAITING
                job.error_message = ""
                reset_list.append(job)
    else:
        requeueable = (STATUS_DONE, STATUS_CANCELLED, STATUS_ERROR)
        for job in jobs:
            if job.status in requeueable:
                job.status = STATUS_WAITING
                job.error_message = ""
                reset_list.append(job)
    return reset_list
