# -*- coding: utf-8 -*-
"""Shared data models and constants (Python 3.8+ / Windows 7 SP1 compatible)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional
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
    cover_pdf_path: Optional[str] = None
    body_pdf_path: Optional[str] = None
    job_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])

    @property
    def total_pages(self) -> int:
        """Total printed page impressions (pages * copies)."""
        effective_pages = self.page_count if self.page_count > 0 else 1
        return effective_pages * max(1, int(self.copies))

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
