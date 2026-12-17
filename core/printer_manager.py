# -*- coding: utf-8 -*-
"""Windows printer enumeration, spooler health monitoring, and SumatraPDF CLI wrapper.

Strict Python 3.8.10 & Windows 7 SP1 compatibility:
- Uses pywin32 (win32print) to enumerate local/network printers and inspect
  live printer + spooler job status (Online, Offline, Paper Out, Jam, Error).
- Invokes portable 32-bit SumatraPDF.exe silently via subprocess without shell
  (CreateProcessW), preserving Unicode/Arabic file paths and printer names.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
import subprocess
from typing import Dict, List, Optional, Tuple

from core.models import (
    COLOR_BW,
    COLOR_COLOR,
    DUPLEX_LONG,
    DUPLEX_SHORT,
    DUPLEX_SIMPLEX,
    PrinterInfo,
    SCALING_FIT,
    SCALING_NOSCALE,
    SCALING_SHRINK,
    normalize_paper_size,
)

# Guarded pywin32 import so tests and static verification work on non-Windows hosts
try:
    import win32print  # type: ignore
except ImportError:
    win32print = None  # type: ignore

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Windows WinSpool PRINTER_STATUS_* bitmask constants (defined explicitly so status
# decoding works identically in unit tests and on all Windows versions)
PRINTER_STATUS_PAUSED = 0x00000001
PRINTER_STATUS_ERROR = 0x00000002
PRINTER_STATUS_PENDING_DELETION = 0x00000004
PRINTER_STATUS_PAPER_JAM = 0x00000008
PRINTER_STATUS_PAPER_OUT = 0x00000010
PRINTER_STATUS_MANUAL_FEED = 0x00000020
PRINTER_STATUS_PAPER_PROBLEM = 0x00000040
PRINTER_STATUS_OFFLINE = 0x00000080
PRINTER_STATUS_IO_ACTIVE = 0x00000100
PRINTER_STATUS_BUSY = 0x00000200
PRINTER_STATUS_PRINTING = 0x00000400
PRINTER_STATUS_OUTPUT_BIN_FULL = 0x00000800
PRINTER_STATUS_NOT_AVAILABLE = 0x00001000
PRINTER_STATUS_WAITING = 0x00002000
PRINTER_STATUS_PROCESSING = 0x00004000
PRINTER_STATUS_INITIALIZING = 0x00008000
PRINTER_STATUS_WARMING_UP = 0x00010000
PRINTER_STATUS_TONER_LOW = 0x00020000
PRINTER_STATUS_NO_TONER = 0x00040000
PRINTER_STATUS_PAGE_PUNT = 0x00080000
PRINTER_STATUS_USER_INTERVENTION = 0x00100000
PRINTER_STATUS_OUT_OF_MEMORY = 0x00200000
PRINTER_STATUS_DOOR_OPEN = 0x00400000
PRINTER_STATUS_SERVER_UNKNOWN = 0x00800000
PRINTER_STATUS_POWER_SAVE = 0x01000000

# Windows PRINTER_ATTRIBUTE_WORK_OFFLINE
PRINTER_ATTRIBUTE_WORK_OFFLINE = 0x00000400

# Windows JOB_STATUS_* bitmask constants for spooler inspection
JOB_STATUS_ERROR = 0x00000002
JOB_STATUS_OFFLINE = 0x00000020
JOB_STATUS_PAPEROUT = 0x00000040
JOB_STATUS_BLOCKED_DEVQ = 0x00000200
JOB_STATUS_USER_INTERVENTION = 0x00010000

# Blocking error conditions (printer must be highlighted red and refused jobs)
_FATAL_STATUS_LABELS: List[Tuple[int, str]] = [
    (PRINTER_STATUS_OFFLINE, "غير متصلة (Offline)"),
    (PRINTER_STATUS_NOT_AVAILABLE, "غير متاحة"),
    (PRINTER_STATUS_PAPER_OUT, "نفد الورق"),
    (PRINTER_STATUS_PAPER_JAM, "انحشار ورق"),
    (PRINTER_STATUS_PAPER_PROBLEM, "مشكلة في الورق"),
    (PRINTER_STATUS_DOOR_OPEN, "باب الطابعة مفتوح"),
    (PRINTER_STATUS_NO_TONER, "نفد الحبر"),
    (PRINTER_STATUS_OUTPUT_BIN_FULL, "درج الإخراج ممتلئ"),
    (PRINTER_STATUS_OUT_OF_MEMORY, "ذاكرة الطابعة ممتلئة"),
    (PRINTER_STATUS_USER_INTERVENTION, "تحتاج تدخل يدوي"),
    (PRINTER_STATUS_ERROR, "خطأ في الطابعة"),
    (PRINTER_STATUS_PAUSED, "متوقفة مؤقتاً"),
    (PRINTER_STATUS_PENDING_DELETION, "قيد الحذف"),
    (PRINTER_STATUS_SERVER_UNKNOWN, "خادم الطباعة غير متاح"),
]

_VALID_DUPLEX_TOKENS = {DUPLEX_SIMPLEX, DUPLEX_LONG, DUPLEX_SHORT}
_VALID_COLOR_TOKENS = {COLOR_BW, COLOR_COLOR}
_VALID_SCALING_TOKENS = {SCALING_FIT, SCALING_NOSCALE, SCALING_SHRINK}


@dataclass
class PrintResult:
    """Result of invoking SumatraPDF to print a single task."""

    success: bool
    return_code: int
    message: str
    command_display: str = ""


def decode_printer_status(
    status_code: int,
    attributes: int = 0,
    job_error_flags: int = 0,
) -> Tuple[bool, bool, bool, str]:
    """Decode Windows printer status & attribute flags into Arabic health info.

    Returns:
        (is_healthy, is_offline, has_error, arabic_status_text)
    """
    reasons: List[str] = []
    is_offline = False
    has_error = False

    if attributes & PRINTER_ATTRIBUTE_WORK_OFFLINE:
        is_offline = True
        reasons.append("وضع عدم الاتصال (Offline)")

    for flag, label in _FATAL_STATUS_LABELS:
        if status_code & flag:
            if flag in (PRINTER_STATUS_OFFLINE, PRINTER_STATUS_NOT_AVAILABLE):
                is_offline = True
            else:
                has_error = True
            if label not in reasons:
                reasons.append(label)

    # Check active spooler job errors (some Windows drivers report paper-out only on the job)
    if job_error_flags & JOB_STATUS_OFFLINE:
        is_offline = True
        if "غير متصلة (Offline)" not in reasons:
            reasons.append("غير متصلة (Offline)")
    if job_error_flags & JOB_STATUS_PAPEROUT:
        has_error = True
        if "نفد الورق" not in reasons:
            reasons.append("نفد الورق")
    if job_error_flags & (JOB_STATUS_ERROR | JOB_STATUS_BLOCKED_DEVQ):
        has_error = True
        if "خطأ في قائمة الطباعة" not in reasons:
            reasons.append("خطأ في قائمة الطباعة")
    if job_error_flags & JOB_STATUS_USER_INTERVENTION:
        has_error = True
        if "تحتاج تدخل يدوي" not in reasons:
            reasons.append("تحتاج تدخل يدوي")

    if reasons:
        return False, is_offline, (has_error or not is_offline), " / ".join(reasons)

    # Non-blocking active / informational states
    if status_code & (PRINTER_STATUS_PRINTING | PRINTER_STATUS_PROCESSING | PRINTER_STATUS_IO_ACTIVE):
        text = "جاري الطباعة"
    elif status_code & PRINTER_STATUS_BUSY:
        text = "مشغولة (جاهزة للاستقبال)"
    elif status_code & (PRINTER_STATUS_WARMING_UP | PRINTER_STATUS_INITIALIZING):
        text = "جاري التسخين"
    elif status_code & PRINTER_STATUS_POWER_SAVE:
        text = "جاهزة (وضع توفير الطاقة)"
    else:
        text = "جاهزة (متصلة)"

    if status_code & PRINTER_STATUS_TONER_LOW:
        text = "{0} - الحبر منخفض".format(text)

    return True, False, False, text


def build_sumatra_settings(
    copies: int = 1,
    duplex: str = DUPLEX_LONG,
    color: str = COLOR_BW,
    scaling: str = SCALING_FIT,
    page_range: str = "",
    collate: bool = True,
    paper_size: str = "",
    auto_bin: bool = False,
) -> str:
    """Build SumatraPDF -print-settings comma-separated string.

    Always enforces ``collate`` when printing multiple copies (copies > 1) so
    every study guide prints complete from page 1 to the last page before the
    next copy begins.

    Supports SumatraPDF 3.7+ ``paper=<size>`` (e.g. ``paper=A4``, ``paper=B5``,
    ``paper=auto``) and optional ``bin=auto`` for automatic tray selection.

    Example output (50 copies, B5, auto tray):
        "fit,duplexlong,monochrome,collate,50x,paper=B5,bin=auto"
    """
    tokens: List[str] = []

    if scaling in _VALID_SCALING_TOKENS:
        tokens.append(scaling)
    else:
        tokens.append(SCALING_FIT)

    if duplex in _VALID_DUPLEX_TOKENS:
        tokens.append(duplex)
    else:
        tokens.append(DUPLEX_LONG)

    if color in _VALID_COLOR_TOKENS:
        tokens.append(color)
    else:
        tokens.append(COLOR_BW)

    safe_copies = max(1, int(copies))
    if safe_copies > 1 and collate:
        tokens.append("collate")

    tokens.append("{0}x".format(safe_copies))

    cleaned_range = (page_range or "").strip()
    if cleaned_range:
        tokens.append(cleaned_range)

    norm_paper = normalize_paper_size(paper_size)
    if norm_paper:
        tokens.append("paper={0}".format(norm_paper))

    if auto_bin:
        tokens.append("bin=auto")

    return ",".join(tokens)


def build_sumatra_command(
    sumatra_path: str,
    printer_name: str,
    pdf_path: str,
    copies: int = 1,
    duplex: str = DUPLEX_LONG,
    color: str = COLOR_BW,
    scaling: str = SCALING_FIT,
    page_range: str = "",
    collate: bool = True,
    paper_size: str = "",
    auto_bin: bool = False,
) -> List[str]:
    """Build exact argument list for silent SumatraPDF printing.

    Passing arguments as a list with shell=False uses CreateProcessW on Windows,
    safely preserving Arabic filenames, Arabic printer names, and spaces.
    """
    settings = build_sumatra_settings(
        copies=copies,
        duplex=duplex,
        color=color,
        scaling=scaling,
        page_range=page_range,
        collate=collate,
        paper_size=paper_size,
        auto_bin=auto_bin,
    )
    return [
        os.path.normpath(sumatra_path),
        "-print-to",
        printer_name,
        "-print-settings",
        settings,
        "-silent",
        os.path.normpath(os.path.abspath(pdf_path)),
    ]


def format_command_for_log(cmd: List[str]) -> str:
    """Format a CLI command list as a properly quoted Windows command string for logs."""
    return subprocess.list2cmdline(cmd)


class PrinterManager:
    """Manages Windows printer discovery, live health checks, and SumatraPDF printing."""

    def __init__(
        self,
        sumatra_path: str,
        timeout_seconds: int = 300,
    ) -> None:
        self.sumatra_path = sumatra_path
        self.timeout_seconds = max(30, int(timeout_seconds))

    def set_sumatra_path(self, sumatra_path: str) -> None:
        self.sumatra_path = sumatra_path

    def set_timeout(self, timeout_seconds: int) -> None:
        self.timeout_seconds = max(30, int(timeout_seconds))

    def is_win32_available(self) -> bool:
        return win32print is not None

    def is_sumatra_available(self) -> bool:
        return bool(self.sumatra_path) and os.path.isfile(self.sumatra_path)

    def _inspect_spooler_job_flags(self, printer_name: str, jobs_count: int) -> int:
        """Inspect active spooler jobs on a printer for driver-reported error flags."""
        if win32print is None or jobs_count <= 0:
            return 0
        handle = None
        flags = 0
        try:
            handle = win32print.OpenPrinter(printer_name)
            jobs = win32print.EnumJobs(handle, 0, min(jobs_count, 16), 1)
            for job in jobs:
                j_status = int(job.get("Status", 0) or 0)
                flags |= j_status
        except Exception:
            pass
        finally:
            if handle is not None:
                try:
                    win32print.ClosePrinter(handle)
                except Exception:
                    pass
        return flags

    def list_printers(self) -> List[PrinterInfo]:
        """Enumerate all local and network Windows printers with live spooler health."""
        if win32print is None:
            return []

        default_name = ""
        try:
            default_name = win32print.GetDefaultPrinter() or ""
        except Exception:
            default_name = ""

        flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
        try:
            raw_printers = win32print.EnumPrinters(flags, None, 2)
        except Exception:
            return []

        results: List[PrinterInfo] = []
        seen = set()

        for entry in raw_printers:
            name = str(entry.get("pPrinterName") or "").strip()
            if not name or name in seen:
                continue
            seen.add(name)

            status_code = int(entry.get("Status", 0) or 0)
            attributes = int(entry.get("Attributes", 0) or 0)
            jobs_count = int(entry.get("cJobs", 0) or 0)
            driver_name = str(entry.get("pDriverName") or "")
            port_name = str(entry.get("pPortName") or "")

            job_flags = self._inspect_spooler_job_flags(name, jobs_count)
            is_healthy, is_offline, has_error, status_text = decode_printer_status(
                status_code=status_code,
                attributes=attributes,
                job_error_flags=job_flags,
            )

            results.append(
                PrinterInfo(
                    name=name,
                    is_healthy=is_healthy,
                    is_offline=is_offline,
                    has_error=has_error,
                    is_default=(name == default_name),
                    status_code=status_code,
                    attributes=attributes,
                    jobs_in_queue=jobs_count,
                    status_text=status_text,
                    driver_name=driver_name,
                    port_name=port_name,
                )
            )

        # Sort: healthy printers first, then default printer, then alphabetical
        results.sort(
            key=lambda p: (
                0 if p.is_healthy else 1,
                0 if p.is_default else 1,
                p.name.lower(),
            )
        )
        return results

    def check_printer_health(self, printer_name: str) -> PrinterInfo:
        """Query live status of a single printer directly from Windows spooler."""
        if not printer_name:
            return PrinterInfo(
                name="",
                is_healthy=False,
                is_offline=True,
                has_error=True,
                status_text="لم يتم تحديد اسم طابعة",
            )

        if win32print is None:
            return PrinterInfo(
                name=printer_name,
                is_healthy=False,
                is_offline=True,
                has_error=True,
                status_text="وحدة الطباعة win32print غير متاحة على هذا النظام",
            )

        handle = None
        try:
            handle = win32print.OpenPrinter(printer_name)
            info = win32print.GetPrinter(handle, 2)
            status_code = int(info.get("Status", 0) or 0)
            attributes = int(info.get("Attributes", 0) or 0)
            jobs_count = int(info.get("cJobs", 0) or 0)
            driver_name = str(info.get("pDriverName") or "")
            port_name = str(info.get("pPortName") or "")

            job_flags = 0
            if jobs_count > 0:
                try:
                    jobs = win32print.EnumJobs(handle, 0, min(jobs_count, 16), 1)
                    for job in jobs:
                        job_flags |= int(job.get("Status", 0) or 0)
                except Exception:
                    pass

            is_healthy, is_offline, has_error, status_text = decode_printer_status(
                status_code=status_code,
                attributes=attributes,
                job_error_flags=job_flags,
            )
            return PrinterInfo(
                name=printer_name,
                is_healthy=is_healthy,
                is_offline=is_offline,
                has_error=has_error,
                status_code=status_code,
                attributes=attributes,
                jobs_in_queue=jobs_count,
                status_text=status_text,
                driver_name=driver_name,
                port_name=port_name,
            )
        except Exception as exc:
            return PrinterInfo(
                name=printer_name,
                is_healthy=False,
                is_offline=True,
                has_error=True,
                status_text="تعذر الاتصال بالطابعة: {0}".format(exc),
            )
        finally:
            if handle is not None:
                try:
                    win32print.ClosePrinter(handle)
                except Exception:
                    pass

    def get_printer_health_map(self) -> Dict[str, PrinterInfo]:
        """Return a dict mapping printer name -> PrinterInfo."""
        return {p.name: p for p in self.list_printers()}

    def print_pdf(
        self,
        pdf_path: str,
        printer_name: str,
        copies: int = 1,
        duplex: str = DUPLEX_LONG,
        color: str = COLOR_BW,
        scaling: str = SCALING_FIT,
        page_range: str = "",
        verify_health: bool = True,
        collate: bool = True,
        paper_size: str = "",
        auto_bin: bool = False,
    ) -> PrintResult:
        """Execute silent printing of a PDF file via SumatraPDF.exe.

        Checks SumatraPDF binary, PDF file existence, and live win32print printer
        health before dispatching. Always enforces ``collate`` for copies > 1.
        """
        if not self.is_sumatra_available():
            return PrintResult(
                success=False,
                return_code=-1,
                message="لم يتم العثور على SumatraPDF.exe في المسار: {0}".format(
                    self.sumatra_path
                ),
            )

        if not pdf_path or not os.path.isfile(pdf_path):
            return PrintResult(
                success=False,
                return_code=-1,
                message="ملف PDF غير موجود للطباعة: {0}".format(pdf_path),
            )

        if verify_health and self.is_win32_available():
            health = self.check_printer_health(printer_name)
            if not health.is_healthy:
                return PrintResult(
                    success=False,
                    return_code=-2,
                    message="تم منع الإرسال إلى الطابعة ({0}): {1}".format(
                        printer_name, health.status_text
                    ),
                )

        cmd = build_sumatra_command(
            sumatra_path=self.sumatra_path,
            printer_name=printer_name,
            pdf_path=pdf_path,
            copies=copies,
            duplex=duplex,
            color=color,
            scaling=scaling,
            page_range=page_range,
            collate=collate,
            paper_size=paper_size,
            auto_bin=auto_bin,
        )
        cmd_display = format_command_for_log(cmd)

        try:
            proc = subprocess.run(
                cmd,
                shell=False,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=self.timeout_seconds,
                creationflags=_CREATE_NO_WINDOW,
            )
            if proc.returncode == 0:
                return PrintResult(
                    success=True,
                    return_code=0,
                    message="تم إرسال الملف بنجاح إلى {0}".format(printer_name),
                    command_display=cmd_display,
                )

            stderr_text = (proc.stderr or proc.stdout or b"").decode(
                "utf-8", errors="replace"
            ).strip()
            return PrintResult(
                success=False,
                return_code=proc.returncode,
                message="فشلت الطباعة عبر SumatraPDF (رمز {0}): {1}".format(
                    proc.returncode, stderr_text or "خطأ غير معروف"
                ),
                command_display=cmd_display,
            )
        except subprocess.TimeoutExpired:
            return PrintResult(
                success=False,
                return_code=-3,
                message="انتهت مهلة إرسال الملف إلى الطابعة ({0}).".format(printer_name),
                command_display=cmd_display,
            )
        except OSError as exc:
            return PrintResult(
                success=False,
                return_code=-4,
                message="تعذر تشغيل SumatraPDF.exe: {0}".format(exc),
                command_display=cmd_display,
            )
