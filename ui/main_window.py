# -*- coding: utf-8 -*-
"""Main Window (Arabic RTL PyQt5) with Drag & Drop Queue, Presets, Saved Batches,
Heavy PDF Fast-Print Optimizer, Auto-Split Color Cover, and Multi-Printer Engine.

Strict Python 3.8.10 & Windows 7 SP1 compatibility:
- ThreadPoolExecutor + thread-safe PyQt5 pyqtSignal updates (zero UI freezing).
- Background file scanning & background printer health polling.
- Per-printer spooler serialization with true multi-printer concurrency.
- Always enforces `collate` on multi-copy SumatraPDF jobs.
- Safe reference-counted cleanup of all converted/split/optimized temp/ PDFs.
"""
from __future__ import annotations

from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
import datetime
import os
import threading
from typing import Dict, List, Optional, Sequence, Tuple
import uuid

from PyQt5.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt5.QtGui import QBrush, QColor, QDragEnterEvent, QDragMoveEvent, QDropEvent, QKeySequence
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QShortcut,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.balancer import build_dispatch_plan
from core.batches import BatchFileItem, BatchManager, SavedBatch
from core.config import AppConfig, ConfigManager
from core.converter import (
    ConversionError,
    cleanup_file,
    cleanup_files,
    cleanup_temp_dir,
    collect_supported_files,
    create_2up_pdf,
    ensure_pdf_and_count,
    get_file_type_label,
    inspect_file_pages,
    optimize_pdf_for_fast_print,
    split_pdf_cover_and_body,
)
from core.models import (
    AUTO_PRINTER,
    AUTO_PRINTER_LABEL,
    COLOR_BW,
    COLOR_COLOR,
    COLOR_LABELS,
    DUPLEX_LABELS,
    DUPLEX_LONG,
    DUPLEX_SHORT,
    DUPLEX_SIMPLEX,
    DispatchTask,
    PAGES_PER_SHEET_1,
    PAGES_PER_SHEET_2,
    PAGES_PER_SHEET_LABELS,
    PAGES_PER_SHEET_ORDER,
    PAPER_DEFAULT,
    PAPER_SIZE_LABELS,
    PAPER_SIZE_ORDER,
    PresetConfig,
    PrintJob,
    PrinterInfo,
    SCALING_FIT,
    STATUS_CANCELLED,
    STATUS_CONVERTING,
    STATUS_DONE,
    STATUS_ERROR,
    STATUS_OPTIMIZING,
    STATUS_PRINTING,
    STATUS_WAITING,
    TARGET_GROUP_BW,
    TARGET_GROUP_COLOR,
    TASK_ROLE_BODY,
    TASK_ROLE_COVER,
    normalize_pages_per_sheet,
    normalize_paper_size,
    requeue_jobs,
    reset_job_if_done,
    shift_page_range_for_body,
    validate_page_range,
)
from core.licensing import (
    APP_PRODUCT_NAME,
    APP_VERSION,
    LicenseManager,
    LicenseStatus,
    SUPPORT_WHATSAPP_BADGE,
    SUPPORT_WHATSAPP_NUMBER,
)
from core.printer_manager import PrinterManager
from ui.batch_dialog import LoadBatchDialog
from ui.license_dialog import LicenseDialog
from ui.settings_dialog import SettingsDialog


# Queue table column indices
COL_INDEX = 0
COL_NAME = 1
COL_TYPE = 2
COL_PAGES = 3
COL_PAGE_RANGE = 4
COL_PAPER_SIZE = 5
COL_PAGES_PER_SHEET = 6
COL_COPIES = 7
COL_DUPLEX = 8
COL_COLOR = 9
COL_SPLIT_COVER = 10
COL_PRINTER = 11
COL_STATUS = 12


def _format_mb(size_bytes: int) -> str:
    return "{0:.2f} MB".format(float(size_bytes) / (1024.0 * 1024.0))


class FileScanWorker(QThread):
    """Background thread to scan files/folders (or saved batch items) and count pages."""

    files_ready = pyqtSignal(list)
    scan_warning = pyqtSignal(str)

    def __init__(
        self,
        paths: Sequence[str],
        default_duplex: str,
        default_color: str,
        default_copies: int,
        default_scaling: str,
        default_split_cover: bool = False,
        default_preset_id: str = "",
        default_page_range: str = "",
        default_paper_size: str = PAPER_DEFAULT,
        default_pages_per_sheet: int = PAGES_PER_SHEET_1,
        default_n_up_rtl: bool = True,
        batch_items: Optional[Sequence[BatchFileItem]] = None,
        copies_override: Optional[int] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._paths = list(paths)
        self._default_duplex = default_duplex
        self._default_color = default_color
        self._default_copies = max(1, int(default_copies))
        self._default_scaling = default_scaling
        self._default_split_cover = bool(default_split_cover)
        self._default_preset_id = default_preset_id
        self._default_page_range = str(default_page_range or "").strip()
        self._default_paper_size = normalize_paper_size(default_paper_size)
        self._default_pages_per_sheet = normalize_pages_per_sheet(default_pages_per_sheet)
        self._default_n_up_rtl = bool(default_n_up_rtl)
        self._batch_items = list(batch_items) if batch_items is not None else None
        self._copies_override = copies_override

    def run(self) -> None:
        jobs: List[PrintJob] = []
        warnings: List[str] = []

        if self._batch_items is not None:
            # Loading pre-validated files from a Saved Batch with per-file settings
            for item in self._batch_items:
                fpath = os.path.normpath(os.path.abspath(item.file_path))
                fname = os.path.basename(fpath)
                ftype = get_file_type_label(fpath)
                copies = (
                    max(1, int(self._copies_override))
                    if self._copies_override is not None
                    else max(1, int(item.copies))
                )
                try:
                    pages, is_exact = inspect_file_pages(fpath)
                    jobs.append(
                        PrintJob(
                            file_path=fpath,
                            file_name=fname,
                            file_type=ftype,
                            page_count=pages,
                            page_count_exact=is_exact,
                            copies=copies,
                            duplex=item.duplex,
                            color=item.color,
                            scaling=item.scaling,
                            assigned_printer=AUTO_PRINTER,
                            status=STATUS_WAITING,
                            preset_id=item.preset_id,
                            split_color_cover=bool(item.split_color_cover),
                            page_range=str(item.page_range or "").strip(),
                            paper_size=normalize_paper_size(item.paper_size),
                            pages_per_sheet=normalize_pages_per_sheet(item.pages_per_sheet),
                            n_up_rtl=bool(item.n_up_rtl),
                        )
                    )
                except ConversionError as exc:
                    jobs.append(
                        PrintJob(
                            file_path=fpath,
                            file_name=fname,
                            file_type=ftype,
                            page_count=0,
                            page_count_exact=False,
                            copies=copies,
                            duplex=item.duplex,
                            color=item.color,
                            scaling=item.scaling,
                            assigned_printer=AUTO_PRINTER,
                            status=STATUS_ERROR,
                            error_message=str(exc),
                            preset_id=item.preset_id,
                            split_color_cover=bool(item.split_color_cover),
                            page_range=str(item.page_range or "").strip(),
                            paper_size=normalize_paper_size(item.paper_size),
                            pages_per_sheet=normalize_pages_per_sheet(item.pages_per_sheet),
                            n_up_rtl=bool(item.n_up_rtl),
                        )
                    )
                    warnings.append("{0}: {1}".format(fname, exc))
        else:
            collected = collect_supported_files(self._paths)
            if not collected:
                self.scan_warning.emit(
                    "لم يتم العثور على ملفات مدعومة (PDF, DOCX, JPG, PNG)."
                )
                self.files_ready.emit([])
                return

            for fpath in collected:
                fname = os.path.basename(fpath)
                ftype = get_file_type_label(fpath)
                try:
                    pages, is_exact = inspect_file_pages(fpath)
                    jobs.append(
                        PrintJob(
                            file_path=fpath,
                            file_name=fname,
                            file_type=ftype,
                            page_count=pages,
                            page_count_exact=is_exact,
                            copies=self._default_copies,
                            duplex=self._default_duplex,
                            color=self._default_color,
                            scaling=self._default_scaling,
                            assigned_printer=AUTO_PRINTER,
                            status=STATUS_WAITING,
                            preset_id=self._default_preset_id,
                            split_color_cover=self._default_split_cover,
                            page_range=self._default_page_range,
                            paper_size=self._default_paper_size,
                            pages_per_sheet=self._default_pages_per_sheet,
                            n_up_rtl=self._default_n_up_rtl,
                        )
                    )
                except ConversionError as exc:
                    jobs.append(
                        PrintJob(
                            file_path=fpath,
                            file_name=fname,
                            file_type=ftype,
                            page_count=0,
                            page_count_exact=False,
                            copies=self._default_copies,
                            duplex=self._default_duplex,
                            color=self._default_color,
                            scaling=self._default_scaling,
                            assigned_printer=AUTO_PRINTER,
                            status=STATUS_ERROR,
                            error_message=str(exc),
                            preset_id=self._default_preset_id,
                            split_color_cover=self._default_split_cover,
                            page_range=self._default_page_range,
                            paper_size=self._default_paper_size,
                            pages_per_sheet=self._default_pages_per_sheet,
                            n_up_rtl=self._default_n_up_rtl,
                        )
                    )
                    warnings.append("{0}: {1}".format(fname, exc))

        if warnings:
            self.scan_warning.emit("\n".join(warnings[:5]))
        self.files_ready.emit(jobs)


class PrinterRefreshWorker(QThread):
    """Non-blocking background thread to query Windows printers and spooler health."""

    printers_loaded = pyqtSignal(list)

    def __init__(
        self,
        printer_manager: PrinterManager,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._printer_manager = printer_manager

    def run(self) -> None:
        printers = self._printer_manager.list_printers()
        self.printers_loaded.emit(printers)


class PrintBatchWorker(QThread):
    """Concurrent conversion, optimization, cover-splitting, and multi-printer worker."""

    job_status_changed = pyqtSignal(str, str, str)  # (job_id, status, detail)
    job_pages_updated = pyqtSignal(str, int, bool)  # (job_id, pages, is_exact)
    job_routing_updated = pyqtSignal(str, str)  # (job_id, routing_text)
    progress_updated = pyqtSignal(int, int)  # (done_steps, total_steps)
    log_message = pyqtSignal(str)
    batch_finished = pyqtSignal(int, int, int)  # (done, errors, cancelled)

    def __init__(
        self,
        jobs: List[PrintJob],
        selected_printers: List[str],
        printer_manager: PrinterManager,
        temp_dir: str,
        soffice_path: str,
        max_workers: int,
        enable_page_balancing: bool,
        enable_copy_splitting: bool,
        auto_clean_temp: bool,
        optimize_heavy_pdfs: bool = False,
        optimize_dpi: int = 175,
        default_color_printers: Optional[List[str]] = None,
        default_bw_printers: Optional[List[str]] = None,
        auto_tray_bin: bool = False,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._jobs = list(jobs)
        self._selected_printers = list(selected_printers)
        self._printer_manager = printer_manager
        self._temp_dir = temp_dir
        self._soffice_path = soffice_path
        self._max_workers = max(1, int(max_workers))
        self._enable_page_balancing = enable_page_balancing
        self._enable_copy_splitting = enable_copy_splitting
        self._auto_clean_temp = auto_clean_temp
        self._optimize_heavy_pdfs = bool(optimize_heavy_pdfs)
        self._optimize_dpi = max(150, min(200, int(optimize_dpi)))
        self._default_color_printers = list(default_color_printers or [])
        self._default_bw_printers = list(default_bw_printers or [])
        self._auto_tray_bin = bool(auto_tray_bin)
        self._cancel_event = threading.Event()

    def request_cancel(self) -> None:
        self._cancel_event.set()

    def _cleanup_job_temps(self, temp_files_by_job: Dict[str, List[str]], job_id: str) -> None:
        if not self._auto_clean_temp:
            return
        paths = temp_files_by_job.pop(job_id, [])
        if paths:
            cleanup_files(paths)

    def run(self) -> None:
        done_jobs = 0
        error_jobs = 0
        cancelled_jobs = 0

        temp_files_by_job: Dict[str, List[str]] = {}
        ready_jobs: List[PrintJob] = []

        if not self._printer_manager.is_sumatra_available():
            msg = "لم يتم العثور على SumatraPDF.exe في المسار: {0}".format(
                self._printer_manager.sumatra_path
            )
            self.log_message.emit("خطأ حرج: " + msg)
            for job in self._jobs:
                self.job_status_changed.emit(job.job_id, STATUS_ERROR, msg)
                error_jobs += 1
            self.batch_finished.emit(0, error_jobs, 0)
            return

        # ------------------------------------------------------------------
        # Phase 1: Convert non-PDFs, split covers (if enabled), and optimize
        # ------------------------------------------------------------------
        self.log_message.emit(
            "بدء تجهيز {0} ملف (التحويل وحساب الصفحات الدقيق)...".format(len(self._jobs))
        )
        total_prep = len(self._jobs)
        self.progress_updated.emit(0, max(1, total_prep * 2))

        prep_done = 0
        for job in self._jobs:
            if self._cancel_event.is_set():
                self.job_status_changed.emit(job.job_id, STATUS_CANCELLED, "تم الإلغاء")
                cancelled_jobs += 1
                continue

            job.cover_pdf_path = None
            job.body_pdf_path = None
            job.range_baked_in_pdf = False
            job_temps: List[str] = []
            temp_files_by_job[job.job_id] = job_temps

            ext = os.path.splitext(job.file_path)[1].lower()
            if ext != ".pdf":
                self.job_status_changed.emit(job.job_id, STATUS_CONVERTING, "")
                self.log_message.emit("جاري تحويل الملف: {0}".format(job.file_name))

            try:
                pdf_path, exact_pages, is_temp = ensure_pdf_and_count(
                    file_path=job.file_path,
                    temp_dir=self._temp_dir,
                    soffice_path=self._soffice_path,
                )
                job.page_count = exact_pages
                job.page_count_exact = True
                if is_temp:
                    job.temp_pdf_path = pdf_path
                    job_temps.append(pdf_path)
                else:
                    job.temp_pdf_path = None
                self.job_pages_updated.emit(job.job_id, exact_pages, True)

                # Validate page_range against exact PDF page count
                range_ok, norm_range, range_err = validate_page_range(
                    job.page_range, max_pages=exact_pages
                )
                if not range_ok:
                    raise ConversionError(range_err)
                job.page_range = norm_range

                is_2up = normalize_pages_per_sheet(job.pages_per_sheet) == PAGES_PER_SHEET_2
                target_2up_paper = job.paper_size if job.paper_size else "A4"

                # Step 1B: Auto-Split Color Cover (only if page 1 is included in page_range)
                should_split_cover = False
                body_rng = ""
                body_cnt = 0
                if job.split_color_cover and exact_pages >= 2:
                    includes_p1, body_rng, body_cnt = shift_page_range_for_body(
                        norm_range, exact_pages
                    )
                    if includes_p1:
                        should_split_cover = True
                    else:
                        self.log_message.emit(
                            "ملاحظة: نطاق الصفحات ({0}) للملف ({1}) لا يشمل صفحة 1؛ ستتم الطباعة مباشرة بدون فصل غلاف.".format(
                                norm_range, job.file_name
                            )
                        )

                if should_split_cover:
                    self.job_status_changed.emit(job.job_id, STATUS_CONVERTING, "فصل الغلاف")
                    cover_pdf, body_pdf, _body_pages = split_pdf_cover_and_body(
                        pdf_path=pdf_path,
                        temp_dir=self._temp_dir,
                    )
                    job_temps.extend([cover_pdf, body_pdf])

                    if self._optimize_heavy_pdfs:
                        self.job_status_changed.emit(job.job_id, STATUS_OPTIMIZING, "")
                        try:
                            opt_cover, c_orig, c_new = optimize_pdf_for_fast_print(
                                pdf_path=cover_pdf,
                                temp_dir=self._temp_dir,
                                target_dpi=self._optimize_dpi,
                                monochrome=False,
                            )
                            job_temps.append(opt_cover)
                            cover_pdf = opt_cover

                            opt_body, b_orig, b_new = optimize_pdf_for_fast_print(
                                pdf_path=body_pdf,
                                temp_dir=self._temp_dir,
                                target_dpi=self._optimize_dpi,
                                monochrome=True,
                            )
                            job_temps.append(opt_body)
                            body_pdf = opt_body

                            self.log_message.emit(
                                "تبسيط الغلاف والداخلي ({0}): {1} -> {2}".format(
                                    job.file_name,
                                    _format_mb(c_orig + b_orig),
                                    _format_mb(c_new + b_new),
                                )
                            )
                        except ConversionError as opt_exc:
                            self.log_message.emit(
                                "تعذر تبسيط ({0})، ستتم الطباعة بالنسخة الأصلية: {1}".format(
                                    job.file_name, opt_exc
                                )
                            )

                    # Apply 2-Up to the interior body pages (keeping cover full-size)
                    if is_2up and body_cnt > 0:
                        self.job_status_changed.emit(
                            job.job_id, STATUS_CONVERTING, "تجهيز 2 في 1"
                        )
                        nup_body = os.path.join(
                            self._temp_dir, "nup2_body_{0}.pdf".format(uuid.uuid4().hex[:10])
                        )
                        nup_sheets = create_2up_pdf(
                            input_pdf=body_pdf,
                            output_pdf=nup_body,
                            target_paper=target_2up_paper,
                            rtl=bool(job.n_up_rtl),
                            page_range=body_rng,
                        )
                        job_temps.append(nup_body)
                        body_pdf = nup_body
                        job.range_baked_in_pdf = True
                        self.log_message.emit(
                            "تجهيز 2 في 1 للداخلي ({0}): {1} ورقة ({2})".format(
                                job.file_name,
                                nup_sheets,
                                "عربي يمين-يسار" if job.n_up_rtl else "يسار-يمين",
                            )
                        )

                    job.cover_pdf_path = cover_pdf
                    job.body_pdf_path = body_pdf
                    self.log_message.emit(
                        "تم فصل الغلاف ({0}): صفحة 1 ألوان + الصفحات الداخلية أبيض وأسود".format(
                            job.file_name
                        )
                    )
                else:
                    if job.split_color_cover and exact_pages < 2:
                        self.log_message.emit(
                            "ملاحظة: الملف ({0}) صفحة واحدة فقط، سيتم طباعته بدون فصل غلاف.".format(
                                job.file_name
                            )
                        )
                    active_pdf = pdf_path
                    # Step 1C: Heavy PDF Fast-Print Optimizer (normal non-split job)
                    if self._optimize_heavy_pdfs:
                        self.job_status_changed.emit(job.job_id, STATUS_OPTIMIZING, "")
                        try:
                            opt_pdf, orig_sz, new_sz = optimize_pdf_for_fast_print(
                                pdf_path=active_pdf,
                                temp_dir=self._temp_dir,
                                target_dpi=self._optimize_dpi,
                                monochrome=(job.color == COLOR_BW),
                            )
                            active_pdf = opt_pdf
                            job.temp_pdf_path = opt_pdf
                            job_temps.append(opt_pdf)
                            self.log_message.emit(
                                "تبسيط الملف ({0}): {1} -> {2}".format(
                                    job.file_name,
                                    _format_mb(orig_sz),
                                    _format_mb(new_sz),
                                )
                            )
                        except ConversionError as opt_exc:
                            self.log_message.emit(
                                "تعذر تبسيط ({0})، ستتم الطباعة بالنسخة الأصلية: {1}".format(
                                    job.file_name, opt_exc
                                )
                            )

                    # Step 1D: 2-Up Imposition (after page_range & optional optimization)
                    if is_2up:
                        self.job_status_changed.emit(
                            job.job_id, STATUS_CONVERTING, "تجهيز 2 في 1"
                        )
                        nup_pdf = os.path.join(
                            self._temp_dir, "nup2_{0}.pdf".format(uuid.uuid4().hex[:10])
                        )
                        nup_sheets = create_2up_pdf(
                            input_pdf=active_pdf,
                            output_pdf=nup_pdf,
                            target_paper=target_2up_paper,
                            rtl=bool(job.n_up_rtl),
                            page_range=norm_range,
                        )
                        job.temp_pdf_path = nup_pdf
                        job.range_baked_in_pdf = True
                        job_temps.append(nup_pdf)
                        self.log_message.emit(
                            "تجهيز 2 في 1 ({0}): {1} ورقة ({2})".format(
                                job.file_name,
                                nup_sheets,
                                "عربي يمين-يسار" if job.n_up_rtl else "يسار-يمين",
                            )
                        )

                ready_jobs.append(job)
            except ConversionError as exc:
                err = str(exc)
                self.job_status_changed.emit(job.job_id, STATUS_ERROR, err)
                self.log_message.emit("فشل تجهيز {0}: {1}".format(job.file_name, err))
                self._cleanup_job_temps(temp_files_by_job, job.job_id)
                error_jobs += 1

            prep_done += 1
            self.progress_updated.emit(prep_done, max(1, total_prep * 2))

        if not ready_jobs or self._cancel_event.is_set():
            for jid in list(temp_files_by_job.keys()):
                self._cleanup_job_temps(temp_files_by_job, jid)
            self.batch_finished.emit(done_jobs, error_jobs, cancelled_jobs)
            return

        # ------------------------------------------------------------------
        # Phase 2: Live printer health check + smart load balancing plan
        # ------------------------------------------------------------------
        printers_to_check = list(self._selected_printers)
        for p in self._default_color_printers + self._default_bw_printers:
            if p and p not in printers_to_check:
                printers_to_check.append(p)
        for job in ready_jobs:
            if job.assigned_printer and job.assigned_printer != AUTO_PRINTER:
                if job.assigned_printer not in printers_to_check:
                    printers_to_check.append(job.assigned_printer)

        healthy_names: List[str] = []
        if self._printer_manager.is_win32_available():
            for pname in printers_to_check:
                info = self._printer_manager.check_printer_health(pname)
                if info.is_healthy:
                    healthy_names.append(pname)
                else:
                    self.log_message.emit(
                        "تحذير: تم استبعاد الطابعة ({0}) لأنها غير جاهزة: {1}".format(
                            pname, info.status_text
                        )
                    )
        else:
            healthy_names = list(printers_to_check)

        plan = build_dispatch_plan(
            jobs=ready_jobs,
            selected_printers=self._selected_printers,
            healthy_printers=healthy_names,
            enable_page_balancing=self._enable_page_balancing,
            enable_copy_splitting=self._enable_copy_splitting,
            color_printers=self._default_color_printers,
            bw_printers=self._default_bw_printers,
            auto_bin=self._auto_tray_bin,
        )

        # Report any jobs skipped because no healthy printer was available
        for job_id, reason in plan.skipped_jobs.items():
            self.job_status_changed.emit(job_id, STATUS_ERROR, reason)
            self.log_message.emit("تخطي ملف: " + reason)
            error_jobs += 1
            self._cleanup_job_temps(temp_files_by_job, job_id)

        if not plan.tasks:
            for jid in list(temp_files_by_job.keys()):
                self._cleanup_job_temps(temp_files_by_job, jid)
            self.batch_finished.emit(done_jobs, error_jobs, cancelled_jobs)
            return

        # Log load balancing summary and notify UI of routing per job
        summary_parts = [
            "{0}: {1} صفحة ({2} مهمة)".format(
                pname, plan.printer_loads.get(pname, 0), plan.printer_job_counts.get(pname, 0)
            )
            for pname in plan.printer_loads
        ]
        self.log_message.emit("خطة توزيع الأحمال -> " + " | ".join(summary_parts))

        tasks_by_job: Dict[str, List[DispatchTask]] = {}
        for task in plan.tasks:
            tasks_by_job.setdefault(task.job_id, []).append(task)

        for jid, jtasks in tasks_by_job.items():
            cover_tasks = [t for t in jtasks if t.task_role == TASK_ROLE_COVER]
            body_tasks = [t for t in jtasks if t.task_role == TASK_ROLE_BODY]
            if cover_tasks and body_tasks:
                c_str = " + ".join("{0}({1})".format(t.printer_name, t.copies) for t in cover_tasks)
                b_str = " + ".join("{0}({1})".format(t.printer_name, t.copies) for t in body_tasks)
                routing_str = "غلاف: {0} | داخلي: {1}".format(c_str, b_str)
            elif len(jtasks) == 1:
                routing_str = jtasks[0].printer_name
            else:
                routing_str = " + ".join(
                    "{0} ({1})".format(t.printer_name, t.copies) for t in jtasks
                )
            self.job_routing_updated.emit(jid, routing_str)

        # ------------------------------------------------------------------
        # Phase 3: Execute tasks concurrently across printers via ThreadPool
        # ------------------------------------------------------------------
        total_tasks = len(plan.tasks)
        completed_tasks = 0
        self.progress_updated.emit(0, total_tasks)

        printer_locks: Dict[str, threading.Lock] = {}
        for task in plan.tasks:
            if task.printer_name not in printer_locks:
                printer_locks[task.printer_name] = threading.Lock()

        state_lock = threading.Lock()
        remaining_parts: Dict[str, int] = {
            jid: len(jtasks) for jid, jtasks in tasks_by_job.items()
        }
        job_errors: Dict[str, List[str]] = {jid: [] for jid in tasks_by_job}
        job_cancelled: Dict[str, bool] = {jid: False for jid in tasks_by_job}
        job_started: Dict[str, bool] = {jid: False for jid in tasks_by_job}

        def execute_task(task: DispatchTask) -> Tuple[DispatchTask, bool, str, bool]:
            if self._cancel_event.is_set():
                return task, False, "تم الإلغاء", True

            with state_lock:
                if not job_started.get(task.job_id, False):
                    job_started[task.job_id] = True
                    self.job_status_changed.emit(task.job_id, STATUS_PRINTING, "")

            with printer_locks[task.printer_name]:
                if self._cancel_event.is_set():
                    return task, False, "تم الإلغاء", True

                role_prefix = ""
                if task.task_role == TASK_ROLE_COVER:
                    role_prefix = "[غلاف ألوان] "
                elif task.task_role == TASK_ROLE_BODY:
                    role_prefix = "[داخلي أبيض وأسود] "

                range_tag = (
                    " [صفحات: {0}]".format(task.page_range)
                    if task.page_range
                    else ""
                )
                paper_tag = (
                    " [مقاس: {0}]".format(task.paper_size)
                    if task.paper_size
                    else ""
                )
                part_tag = (
                    " [جزء {0}/{1} - {2} نسخة]".format(
                        task.part_index, task.total_parts, task.copies
                    )
                    if task.total_parts > 1
                    else " [{0} نسخة]".format(task.copies)
                )
                self.log_message.emit(
                    "إرسال {0}{1}{2}{3}{4} -> {5}".format(
                        role_prefix,
                        task.file_name,
                        range_tag,
                        paper_tag,
                        part_tag,
                        task.printer_name,
                    )
                )
                res = self._printer_manager.print_pdf(
                    pdf_path=task.pdf_path,
                    printer_name=task.printer_name,
                    copies=task.copies,
                    duplex=task.duplex,
                    color=task.color,
                    scaling=task.scaling,
                    page_range=task.page_range,
                    verify_health=True,
                    collate=task.collate,
                    paper_size=task.paper_size,
                    auto_bin=task.auto_bin,
                )
                return task, res.success, res.message, False

        worker_count = min(
            self._max_workers,
            max(1, len(printer_locks)),
            max(1, total_tasks),
        )
        # Python 3.8 compatible shutdown (no cancel_futures argument)
        executor = ThreadPoolExecutor(max_workers=worker_count)
        futures: List[Future] = []
        try:
            for task in plan.tasks:
                futures.append(executor.submit(execute_task, task))

            pending = set(futures)
            while pending:
                finished, pending = wait(pending, timeout=0.25, return_when=FIRST_COMPLETED)
                for fut in finished:
                    try:
                        task, ok, msg, was_cancelled = fut.result()
                    except Exception as exc:
                        self.log_message.emit("خطأ غير متوقع أثناء الطباعة: {0}".format(exc))
                        completed_tasks += 1
                        self.progress_updated.emit(completed_tasks, total_tasks)
                        continue

                    completed_tasks += 1
                    self.progress_updated.emit(completed_tasks, total_tasks)

                    jid = task.job_id
                    if was_cancelled:
                        job_cancelled[jid] = True
                    elif not ok:
                        job_errors[jid].append("{0}: {1}".format(task.printer_name, msg))
                        self.log_message.emit(
                            "خطأ طباعة ({0} -> {1}): {2}".format(
                                task.file_name, task.printer_name, msg
                            )
                        )
                    else:
                        self.log_message.emit(
                            "تم الإرسال: {0} ({1} نسخة) -> {2}".format(
                                task.file_name, task.copies, task.printer_name
                            )
                        )

                    remaining_parts[jid] -= 1
                    if remaining_parts[jid] <= 0:
                        if job_errors[jid]:
                            err_text = " | ".join(job_errors[jid])
                            self.job_status_changed.emit(jid, STATUS_ERROR, err_text)
                            error_jobs += 1
                        elif job_cancelled[jid]:
                            self.job_status_changed.emit(jid, STATUS_CANCELLED, "تم الإلغاء")
                            cancelled_jobs += 1
                        else:
                            self.job_status_changed.emit(jid, STATUS_DONE, "")
                            done_jobs += 1

                        self._cleanup_job_temps(temp_files_by_job, jid)
        finally:
            executor.shutdown(wait=True)
            for jid in list(temp_files_by_job.keys()):
                self._cleanup_job_temps(temp_files_by_job, jid)

        self.batch_finished.emit(done_jobs, error_jobs, cancelled_jobs)


class DropQueueTable(QTableWidget):
    """QTableWidget supporting multi-file and folder Drag & Drop."""

    paths_dropped = pyqtSignal(list)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.setDragDropOverwriteMode(False)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        if not event.mimeData().hasUrls():
            event.ignore()
            return
        paths: List[str] = []
        for url in event.mimeData().urls():
            local = url.toLocalFile()
            if local:
                paths.append(local)
        if paths:
            self.paths_dropped.emit(paths)
            event.acceptProposedAction()
        else:
            event.ignore()


class MainWindow(QMainWindow):
    """Main Arabic RTL window for PrintFlow Pro batch printing and multi-printer load balancing."""

    def __init__(
        self,
        config_manager: ConfigManager,
        license_manager: Optional[LicenseManager] = None,
    ) -> None:
        super().__init__()
        self.setLayoutDirection(Qt.RightToLeft)
        self.setAcceptDrops(True)

        self._config_manager = config_manager
        self._config: AppConfig = self._config_manager.load()
        self._license_manager = license_manager or LicenseManager()
        self._license_status: Optional[LicenseStatus] = None
        self._batch_manager = BatchManager()
        self._printer_manager = PrinterManager(
            sumatra_path=self._config.resolve_sumatra_path(),
            timeout_seconds=self._config.print_timeout_seconds,
        )

        self._jobs: List[PrintJob] = []
        self._jobs_by_id: Dict[str, PrintJob] = {}
        self._printers: List[PrinterInfo] = []
        self._printers_by_name: Dict[str, PrinterInfo] = {}
        self._selected_printer_names: List[str] = []
        self._preset_shortcuts: List[QShortcut] = []
        self._active_preset_id: str = ""

        self._scan_worker: Optional[FileScanWorker] = None
        self._refresh_worker: Optional[PrinterRefreshWorker] = None
        self._print_worker: Optional[PrintBatchWorker] = None
        self._is_printing = False
        self._updating_printer_list = False

        self.setWindowTitle("{0} — نظام الطباعة الجماعية وتوزيع الأحمال".format(APP_PRODUCT_NAME))
        self.resize(1380, 840)
        self.setMinimumSize(1080, 700)

        self._build_ui()
        self._rebuild_preset_buttons()
        self._update_header_summary()

        # Branded status bar with support WhatsApp badge
        self.statusBar().setLayoutDirection(Qt.RightToLeft)
        self.statusBar().showMessage(
            "{0} v{1}  |  {2}".format(APP_PRODUCT_NAME, APP_VERSION, SUPPORT_WHATSAPP_BADGE)
        )

        # Evaluate offline license state & auto-open License Dialog if expired/unlicensed/tampered
        self._refresh_license_status(auto_prompt=False)
        if self._license_status is not None and not self._license_status.is_valid:
            QTimer.singleShot(200, self._open_license_dialog)

        # Startup temp cleanup if enabled
        if self._config.auto_clean_temp:
            cleanup_temp_dir(self._config.resolve_temp_dir())

        # Initial printer scan + periodic live health monitoring every 6 seconds
        self._refresh_printers()
        self._printer_timer = QTimer(self)
        self._printer_timer.setInterval(6000)
        self._printer_timer.timeout.connect(self._on_auto_refresh_timer)
        self._printer_timer.start()

        # Periodic license & anti-clock-rollback check every 10 minutes
        self._license_timer = QTimer(self)
        self._license_timer.setInterval(600000)
        self._license_timer.timeout.connect(self._on_periodic_license_check)
        self._license_timer.start()

        # Print keyboard shortcuts (Ctrl+P / F5)
        QShortcut(QKeySequence("Ctrl+P"), self, activated=self._on_start_print)
        QShortcut(QKeySequence("F5"), self, activated=self._on_start_print)

        if not self._printer_manager.is_sumatra_available():
            self._append_log(
                "تنبيه: لم يتم العثور على SumatraPDF.exe في ({0}). "
                "يرجى وضعه داخل مجلد bin/ أو تعديل المسار من الإعدادات.".format(
                    self._printer_manager.sumatra_path
                )
            )

    # ------------------------------------------------------------------
    # Drag & Drop on entire window
    # ------------------------------------------------------------------
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        if not event.mimeData().hasUrls():
            event.ignore()
            return
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.toLocalFile()]
        if paths:
            self._enqueue_paths(paths)
            event.acceptProposedAction()

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        central = QWidget()
        central.setLayoutDirection(Qt.RightToLeft)
        self.setCentralWidget(central)

        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # 1. Top Header Bar
        main_layout.addWidget(self._build_header_bar())

        # 1B. License Warning / Expiry Banner (shown when <= 7 days left or expired/tampered)
        self.license_banner = self._build_license_banner()
        self.license_banner.setVisible(False)
        main_layout.addWidget(self.license_banner)

        # Content body
        body_widget = QWidget()
        body_layout = QVBoxLayout(body_widget)
        body_layout.setContentsMargins(12, 10, 12, 10)
        body_layout.setSpacing(10)

        # 2. One-Click Arabic Presets Bar
        self.preset_group = QGroupBox("الأزرار الجاهزة السريعة (ضغطة واحدة)")
        self.preset_bar_layout = QHBoxLayout(self.preset_group)
        self.preset_bar_layout.setSpacing(10)
        body_layout.addWidget(self.preset_group)

        # 3. Main Splitter: Queue (Right) + Printers & Load Balancer (Left)
        splitter = QSplitter(Qt.Horizontal)
        splitter.setLayoutDirection(Qt.RightToLeft)

        splitter.addWidget(self._build_queue_panel())
        splitter.addWidget(self._build_printers_panel())
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([970, 360])

        body_layout.addWidget(splitter, 1)

        # 4. Bottom Action Bar & Activity Log
        body_layout.addWidget(self._build_bottom_bar())

        main_layout.addWidget(body_widget, 1)

    def _build_header_bar(self) -> QFrame:
        header = QFrame()
        header.setObjectName("HeaderBar")
        layout = QHBoxLayout(header)
        layout.setContentsMargins(16, 10, 16, 10)
        layout.setSpacing(12)

        title = QLabel(APP_PRODUCT_NAME)
        title.setObjectName("HeaderTitle")

        self.branch_badge = QLabel(self._config.branch_name)
        self.branch_badge.setObjectName("BranchBadge")

        self.license_badge_label = QLabel("")
        self.license_badge_label.setObjectName("LicenseBadgeActive")

        self.header_stats_label = QLabel("الملفات: 0  |  الصفحات: 0  |  إجمالي الطباعة: 0 صفحة")
        self.header_stats_label.setObjectName("HeaderStats")

        self.license_btn = QPushButton("الترخيص والتفعيل")
        self.license_btn.setObjectName("HeaderLicenseBtn")
        self.license_btn.clicked.connect(self._open_license_dialog)

        self.settings_btn = QPushButton("الإعدادات والطابعات")
        self.settings_btn.setObjectName("HeaderSettingsBtn")
        self.settings_btn.clicked.connect(self._open_settings)

        layout.addWidget(title)
        layout.addWidget(self.branch_badge)
        layout.addWidget(self.license_badge_label)
        layout.addStretch(1)
        layout.addWidget(self.header_stats_label)
        layout.addWidget(self.license_btn)
        layout.addWidget(self.settings_btn)
        return header

    def _build_license_banner(self) -> QFrame:
        banner = QFrame()
        banner.setObjectName("LicenseWarningBanner")
        layout = QHBoxLayout(banner)
        layout.setContentsMargins(16, 6, 16, 6)
        layout.setSpacing(12)

        self.license_banner_label = QLabel("")
        self.license_banner_label.setObjectName("LicenseBannerTextWarn")
        self.license_banner_label.setWordWrap(True)

        self.license_banner_btn = QPushButton("تجديد / تفعيل الآن")
        self.license_banner_btn.setObjectName("ActionBlueBtn")
        self.license_banner_btn.clicked.connect(self._open_license_dialog)

        layout.addWidget(self.license_banner_label, 1)
        layout.addWidget(self.license_banner_btn)
        return banner

    def _build_queue_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        # Main Toolbar: Files + Saved Batches + Heavy PDF Optimizer
        top_controls = QHBoxLayout()
        top_controls.setSpacing(8)

        self.add_files_btn = QPushButton("+ إضافة ملفات")
        self.add_files_btn.setObjectName("ActionBlueBtn")
        self.add_files_btn.clicked.connect(self._on_add_files)

        self.add_folder_btn = QPushButton("+ إضافة مجلد كامل")
        self.add_folder_btn.setObjectName("ActionBlueBtn")
        self.add_folder_btn.clicked.connect(self._on_add_folder)

        self.save_batch_btn = QPushButton("حفظ القائمة كباقة")
        self.save_batch_btn.setToolTip("حفظ الملفات الحالية وإعداداتها كباقة مذكرات جاهزة")
        self.save_batch_btn.clicked.connect(self._on_save_batch)

        self.open_batch_btn = QPushButton("فتح باقة")
        self.open_batch_btn.setToolTip("تحميل باقة مذكرات محفوظة مع إمكانية توحيد عدد النسخ")
        self.open_batch_btn.clicked.connect(self._on_open_batch)

        self.remove_selected_btn = QPushButton("حذف المحدد")
        self.remove_selected_btn.clicked.connect(self._on_remove_selected)

        self.clear_done_btn = QPushButton("مسح المكتمل")
        self.clear_done_btn.clicked.connect(self._on_clear_done)

        self.requeue_btn = QPushButton("إعادة للانتظار")
        self.requeue_btn.setToolTip(
            "إعادة الملفات المحددة (أو كل الملفات المكتملة/الملغاة/الخاطئة) إلى حالة الانتظار لإعادة طباعتها"
        )
        self.requeue_btn.clicked.connect(self._on_requeue_jobs)

        self.clear_all_btn = QPushButton("مسح الكل")
        self.clear_all_btn.clicked.connect(self._on_clear_all)

        top_controls.addWidget(self.add_files_btn)
        top_controls.addWidget(self.add_folder_btn)
        top_controls.addWidget(self.save_batch_btn)
        top_controls.addWidget(self.open_batch_btn)
        top_controls.addWidget(self.remove_selected_btn)
        top_controls.addWidget(self.clear_done_btn)
        top_controls.addWidget(self.requeue_btn)
        top_controls.addWidget(self.clear_all_btn)
        top_controls.addStretch(1)
        layout.addLayout(top_controls)

        # Optimizer & Global Settings Override Bar
        global_group = QGroupBox("تعديل جماعي سريع وخيارات الطباعة الذكية")
        global_outer = QVBoxLayout(global_group)
        global_outer.setSpacing(6)

        global_row1 = QHBoxLayout()
        global_row1.setSpacing(10)

        global_row1.addWidget(QLabel("النسخ:"))
        self.global_copies_spin = QSpinBox()
        self.global_copies_spin.setRange(1, 9999)
        self.global_copies_spin.setValue(1)
        self.global_copies_spin.setMinimumWidth(75)
        global_row1.addWidget(self.global_copies_spin)

        global_row1.addWidget(QLabel("الوجهين:"))
        self.global_duplex_combo = QComboBox()
        for key in (DUPLEX_LONG, DUPLEX_SIMPLEX, DUPLEX_SHORT):
            self.global_duplex_combo.addItem(DUPLEX_LABELS[key], key)
        global_row1.addWidget(self.global_duplex_combo)

        global_row1.addWidget(QLabel("الألوان:"))
        self.global_color_combo = QComboBox()
        for key in (COLOR_BW, COLOR_COLOR):
            self.global_color_combo.addItem(COLOR_LABELS[key], key)
        global_row1.addWidget(self.global_color_combo)

        global_row1.addWidget(QLabel("مقاس الورق:"))
        self.global_paper_size_combo = QComboBox()
        for key in PAPER_SIZE_ORDER:
            self.global_paper_size_combo.addItem(PAPER_SIZE_LABELS[key], key)
        self.global_paper_size_combo.setToolTip(
            "اختيار مقاس الورق (يرسل paper=A4 / paper=B5 / paper=auto في SumatraPDF)"
        )
        global_row1.addWidget(self.global_paper_size_combo)

        global_row1.addWidget(QLabel("في الورقة:"))
        self.global_pages_per_sheet_combo = QComboBox()
        for key in PAGES_PER_SHEET_ORDER:
            self.global_pages_per_sheet_combo.addItem(PAGES_PER_SHEET_LABELS[key], key)
        self.global_pages_per_sheet_combo.setToolTip(
            "1 صفحة = عادي | 2 في 1 = دمج ورقتين جنباً إلى جنب في ورقة واحدة بالعرض"
        )
        global_row1.addWidget(self.global_pages_per_sheet_combo)

        global_row1.addWidget(QLabel("نطاق الصفحات:"))
        self.global_page_range_edit = QLineEdit()
        self.global_page_range_edit.setPlaceholderText("الكل")
        self.global_page_range_edit.setFixedWidth(90)
        self.global_page_range_edit.setAlignment(Qt.AlignCenter)
        self.global_page_range_edit.setToolTip(
            "اتركه فارغاً لطباعة كل الصفحات، أو أدخل نطاقاً مثل: 1-36 أو 5 أو 1-5,10-12"
        )
        global_row1.addWidget(self.global_page_range_edit)

        self.apply_all_btn = QPushButton("تطبيق على الكل")
        self.apply_all_btn.clicked.connect(lambda: self._apply_global_settings(selected_only=False))
        self.apply_selected_btn = QPushButton("تطبيق على المحدد")
        self.apply_selected_btn.clicked.connect(lambda: self._apply_global_settings(selected_only=True))

        global_row1.addWidget(self.apply_all_btn)
        global_row1.addWidget(self.apply_selected_btn)
        global_row1.addStretch(1)
        global_outer.addLayout(global_row1)

        # Row 2: Heavy PDF Optimizer + Auto-Split Color Cover + 2-Up RTL order checkboxes
        global_row2 = QHBoxLayout()
        global_row2.setSpacing(16)

        self.optimize_pdf_checkbox = QCheckBox("تبسيط الملفات التقيلة للطباعة السريعة")
        self.optimize_pdf_checkbox.setChecked(self._config.optimize_heavy_pdfs)
        self.optimize_pdf_checkbox.setToolTip(
            "ضغط ملفات PDF وتقليص الصور الكبيرة إلى 150-200 DPI (ورمادي للأبيض والأسود) لمنع تعليق الطابعة"
        )
        self.optimize_pdf_checkbox.stateChanged.connect(self._on_optimizer_toggled)

        self.global_split_cover_checkbox = QCheckBox("فصل صفحة 1 ألوان والباقي أبيض وأسود")
        self.global_split_cover_checkbox.setChecked(False)
        self.global_split_cover_checkbox.setToolTip(
            "إرسال صفحة 1 تلقائياً لطابعة الألوان (وش واحد) والصفحات من 2 للنهاية لطابعات الأبيض والأسود (وش وضهر)"
        )

        self.n_up_rtl_checkbox = QCheckBox("ترتيب عربي 2 في 1 (صفحة 1 يمين، 2 يسار)")
        self.n_up_rtl_checkbox.setChecked(bool(self._config.n_up_rtl))
        self.n_up_rtl_checkbox.setToolTip(
            "عند اختيار (2 في 1): التفعيل يضع الصفحة الأولى يمين والثانية يسار للمذكرات العربية؛ الإلغاء يضع الأولى يسار والثانية يمين للمذكرات الإنجليزية"
        )
        self.n_up_rtl_checkbox.stateChanged.connect(self._on_n_up_rtl_toggled)

        global_row2.addWidget(self.optimize_pdf_checkbox)
        global_row2.addWidget(self.global_split_cover_checkbox)
        global_row2.addWidget(self.n_up_rtl_checkbox)
        global_row2.addStretch(1)
        global_outer.addLayout(global_row2)

        layout.addWidget(global_group)

        # Drop hint banner
        drop_banner = QFrame()
        drop_banner.setObjectName("DropBanner")
        banner_layout = QHBoxLayout(drop_banner)
        banner_layout.setContentsMargins(10, 4, 10, 4)
        banner_label = QLabel(
            "اسحب وأفلت الملفات أو المجلدات هنا مباشرة (PDF, DOCX, JPG, JPEG, PNG) — الترتيب التلقائي (Collate) مفعل دائماً"
        )
        banner_label.setObjectName("DropBannerText")
        banner_label.setAlignment(Qt.AlignCenter)
        banner_layout.addWidget(banner_label)
        layout.addWidget(drop_banner)

        # Job Queue Table
        self.queue_table = DropQueueTable()
        self.queue_table.setLayoutDirection(Qt.RightToLeft)
        self.queue_table.setColumnCount(13)
        self.queue_table.setHorizontalHeaderLabels(
            [
                "#",
                "اسم الملف",
                "النوع",
                "الصفحات",
                "نطاق الصفحات",
                "مقاس الورق",
                "في الورقة",
                "النسخ",
                "الوجهين",
                "الألوان",
                "فصل الغلاف",
                "الطابعة المخصصة",
                "الحالة",
            ]
        )
        self.queue_table.setAlternatingRowColors(True)
        self.queue_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.queue_table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.queue_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.queue_table.verticalHeader().setVisible(False)
        self.queue_table.verticalHeader().setDefaultSectionSize(40)

        header = self.queue_table.horizontalHeader()
        header.setSectionResizeMode(COL_INDEX, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(COL_NAME, QHeaderView.Stretch)
        header.setSectionResizeMode(COL_TYPE, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(COL_PAGES, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(COL_PAGE_RANGE, QHeaderView.Interactive)
        header.resizeSection(COL_PAGE_RANGE, 90)
        header.setSectionResizeMode(COL_PAPER_SIZE, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(COL_PAGES_PER_SHEET, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(COL_COPIES, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(COL_DUPLEX, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(COL_COLOR, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(COL_SPLIT_COVER, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(COL_PRINTER, QHeaderView.Interactive)
        header.resizeSection(COL_PRINTER, 170)
        header.setSectionResizeMode(COL_STATUS, QHeaderView.ResizeToContents)

        self.queue_table.paths_dropped.connect(self._enqueue_paths)
        layout.addWidget(self.queue_table, 1)

        return panel

    def _build_printers_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        printers_group = QGroupBox("الطابعات المتصلة وحالة التشغيل")
        p_layout = QVBoxLayout(printers_group)
        p_layout.setSpacing(8)

        p_toolbar = QHBoxLayout()
        self.refresh_printers_btn = QPushButton("تحديث الطابعات")
        self.refresh_printers_btn.clicked.connect(self._refresh_printers)

        self.select_all_healthy_btn = QPushButton("تحديد الجاهزة")
        self.select_all_healthy_btn.clicked.connect(self._select_all_healthy_printers)

        p_toolbar.addWidget(self.refresh_printers_btn)
        p_toolbar.addWidget(self.select_all_healthy_btn)
        p_layout.addLayout(p_toolbar)

        self.printers_list = QListWidget()
        self.printers_list.setLayoutDirection(Qt.RightToLeft)
        self.printers_list.itemChanged.connect(self._on_printer_item_changed)
        p_layout.addWidget(self.printers_list, 1)

        layout.addWidget(printers_group, 1)

        # Smart Load Balancing Options
        balance_group = QGroupBox("توزيع الأحمال الذكي (عند اختيار طابعتين أو أكثر)")
        b_layout = QVBoxLayout(balance_group)
        b_layout.setSpacing(6)

        self.page_balance_checkbox = QCheckBox("توزيع الملفات بالتساوي حسب عدد الصفحات")
        self.page_balance_checkbox.setChecked(self._config.enable_page_balancing)
        self.page_balance_checkbox.stateChanged.connect(self._on_balancing_options_changed)

        self.copy_split_checkbox = QCheckBox("تقسيم النسخ بالتساوي على الطابعات المختارة")
        self.copy_split_checkbox.setChecked(self._config.enable_copy_splitting)
        self.copy_split_checkbox.stateChanged.connect(self._on_balancing_options_changed)

        self.balance_preview_label = QLabel("اختر طابعة واحدة على الأقل وأضف ملفات لمعاينة التوزيع.")
        self.balance_preview_label.setObjectName("BalancePreview")
        self.balance_preview_label.setWordWrap(True)

        b_layout.addWidget(self.page_balance_checkbox)
        b_layout.addWidget(self.copy_split_checkbox)
        b_layout.addWidget(self.balance_preview_label)

        layout.addWidget(balance_group)
        return panel

    def _build_bottom_bar(self) -> QWidget:
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        controls_row = QHBoxLayout()
        controls_row.setSpacing(12)

        self.start_print_btn = QPushButton("ابدأ الطباعة الآن (F5)")
        self.start_print_btn.setObjectName("PrimaryPrintBtn")
        self.start_print_btn.clicked.connect(self._on_start_print)

        self.stop_print_btn = QPushButton("إلغاء الطباعة")
        self.stop_print_btn.setObjectName("DangerBtn")
        self.stop_print_btn.setEnabled(False)
        self.stop_print_btn.clicked.connect(self._on_cancel_print)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("جاهز للطباعة")

        self.toggle_log_btn = QPushButton("سجل التشغيل")
        self.toggle_log_btn.setCheckable(True)
        self.toggle_log_btn.setChecked(False)
        self.toggle_log_btn.toggled.connect(self._toggle_log_view)

        controls_row.addWidget(self.start_print_btn)
        controls_row.addWidget(self.stop_print_btn)
        controls_row.addWidget(self.progress_bar, 1)
        controls_row.addWidget(self.toggle_log_btn)
        layout.addLayout(controls_row)

        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("LogView")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumHeight(125)
        self.log_view.setVisible(False)
        layout.addWidget(self.log_view)

        return container

    # ------------------------------------------------------------------
    # Presets Bar
    # ------------------------------------------------------------------
    def _rebuild_preset_buttons(self) -> None:
        while self.preset_bar_layout.count():
            item = self.preset_bar_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

        for sc in self._preset_shortcuts:
            sc.setParent(None)
            sc.deleteLater()
        self._preset_shortcuts.clear()

        for preset in self._config.presets:
            caption = preset.name
            if preset.shortcut:
                caption = "[{0}]  {1}".format(preset.shortcut, preset.name)

            btn = QPushButton(caption)
            btn.setProperty("presetRole", preset.target_group)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, p=preset: self._apply_preset(p))
            self.preset_bar_layout.addWidget(btn, 1)

            if preset.shortcut:
                shortcut = QShortcut(QKeySequence(preset.shortcut), self)
                shortcut.activated.connect(lambda p=preset: self._apply_preset(p))
                self._preset_shortcuts.append(shortcut)

        self.preset_bar_layout.addStretch(0)

    def _apply_preset(self, preset: PresetConfig) -> None:
        if self._is_printing:
            return

        self._active_preset_id = preset.id

        d_idx = self.global_duplex_combo.findData(preset.duplex)
        if d_idx >= 0:
            self.global_duplex_combo.setCurrentIndex(d_idx)
        c_idx = self.global_color_combo.findData(preset.color)
        if c_idx >= 0:
            self.global_color_combo.setCurrentIndex(c_idx)
        p_idx = self.global_paper_size_combo.findData(preset.paper_size)
        if p_idx >= 0:
            self.global_paper_size_combo.setCurrentIndex(p_idx)
        n_idx = self.global_pages_per_sheet_combo.findData(
            normalize_pages_per_sheet(preset.pages_per_sheet)
        )
        if n_idx >= 0:
            self.global_pages_per_sheet_combo.setCurrentIndex(n_idx)
        if preset.copies > 1:
            self.global_copies_spin.setValue(preset.copies)

        selected_rows = self._get_selected_row_indices()
        target_jobs: List[PrintJob] = []
        if selected_rows:
            for row in selected_rows:
                job = self._get_job_at_row(row)
                if job is not None:
                    target_jobs.append(job)
        else:
            target_jobs = [j for j in self._jobs if j.status != STATUS_DONE]

        for job in target_jobs:
            job.duplex = preset.duplex
            job.color = preset.color
            job.scaling = preset.scaling
            job.paper_size = normalize_paper_size(preset.paper_size)
            job.pages_per_sheet = normalize_pages_per_sheet(preset.pages_per_sheet)
            job.n_up_rtl = bool(self.n_up_rtl_checkbox.isChecked())
            job.preset_id = preset.id
            if preset.copies > 1:
                job.copies = preset.copies
            job.assigned_printer = AUTO_PRINTER
            reset_job_if_done(job)
            if job.status in (STATUS_ERROR, STATUS_CANCELLED):
                job.status = STATUS_WAITING
                job.error_message = ""
            self._sync_job_row_widgets(job)

        if preset.target_group == TARGET_GROUP_BW:
            self._select_printers_by_group(
                self._config.default_bw_printers,
                group_label="الأبيض والأسود",
            )
        elif preset.target_group == TARGET_GROUP_COLOR:
            self._select_printers_by_group(
                self._config.default_color_printers,
                group_label="الألوان",
            )

        self._update_header_summary()
        self._update_balance_preview()
        self._append_log("تم تطبيق الإعداد السريع: {0}".format(preset.name))

    def _select_printers_by_group(
        self,
        configured_names: List[str],
        group_label: str,
    ) -> None:
        if not configured_names:
            self._append_log(
                "ملاحظة: لم يتم تعيين طابعات ({0}) افتراضية في الإعدادات بعد.".format(
                    group_label
                )
            )
            return

        healthy_matches = [
            name
            for name in configured_names
            if name in self._printers_by_name and self._printers_by_name[name].is_healthy
        ]
        if not healthy_matches:
            self._append_log(
                "تنبيه: طابعات ({0}) الافتراضية غير متصلة حالياً أو بها خطأ.".format(
                    group_label
                )
            )
            return

        self._updating_printer_list = True
        try:
            for idx in range(self.printers_list.count()):
                item = self.printers_list.item(idx)
                pname = item.data(Qt.UserRole)
                if not pname:
                    continue
                if pname in healthy_matches:
                    item.setCheckState(Qt.Checked)
                elif item.flags() & Qt.ItemIsUserCheckable:
                    item.setCheckState(Qt.Unchecked)
            self._selected_printer_names = list(healthy_matches)
        finally:
            self._updating_printer_list = False

    # ------------------------------------------------------------------
    # Saved Batches (باقات المذكرات الجاهزة)
    # ------------------------------------------------------------------
    def _on_save_batch(self) -> None:
        if self._is_printing:
            return
        if not self._jobs:
            QMessageBox.information(
                self,
                "حفظ القائمة كباقة",
                "القائمة فارغة حالياً. أضف الملفات أولاً ثم احفظها كباقة.",
            )
            return

        name, ok = QInputDialog.getText(
            self,
            "حفظ القائمة كباقة مذكرات",
            "أدخل اسم الباقة (مثال: مذكرات فرقة أولى):",
        )
        if not ok:
            return
        cleaned_name = name.strip()
        if not cleaned_name:
            QMessageBox.warning(self, "تنبيه", "يرجى إدخال اسم صحيح للباقة.")
            return

        existing = self._batch_manager.find_by_name(cleaned_name)
        if existing is not None:
            reply = QMessageBox.question(
                self,
                "الباقة موجودة مسبقاً",
                "توجد باقة محفوظة بنفس الاسم ({0}). هل تريد تحديثها بالقائمة الحالية؟".format(
                    cleaned_name
                ),
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.Yes,
            )
            if reply != QMessageBox.Yes:
                return

        items = [BatchFileItem.from_print_job(job) for job in self._jobs]
        batch = SavedBatch(
            name=cleaned_name,
            items=items,
            preset_id=self._active_preset_id,
        )
        self._batch_manager.save_batch(batch)
        self._append_log(
            "تم حفظ الباقة ({0}) بعدد {1} ملف في batches.json.".format(
                cleaned_name, len(items)
            )
        )
        QMessageBox.information(
            self,
            "تم حفظ الباقة",
            "تم حفظ الباقة ({0}) بنجاح ({1} ملف).".format(cleaned_name, len(items)),
        )

    def _on_open_batch(self) -> None:
        if self._is_printing:
            return
        if self._scan_worker is not None and self._scan_worker.isRunning():
            QMessageBox.information(
                self,
                "جاري التحميل",
                "يتم حالياً تحميل ملفات أخرى، يرجى الانتظار لحظة.",
            )
            return

        dlg = LoadBatchDialog(batch_manager=self._batch_manager, parent=self)
        if dlg.exec_() != QDialog.Accepted:
            return

        batch, unified_copies, replace_queue = dlg.get_result()
        if batch is None:
            return

        valid_items, missing_paths = BatchManager.validate_batch_files(batch)
        if missing_paths:
            shown = "\n".join("• " + p for p in missing_paths[:12])
            extra = (
                "\n... وعدد {0} ملفات أخرى مفقودة.".format(len(missing_paths) - 12)
                if len(missing_paths) > 12
                else ""
            )
            QMessageBox.warning(
                self,
                "تنبيه: ملفات مفقودة في الباقة",
                "بعض الملفات في الباقة ({0}) غير موجودة أو تم نقلها من مكانها ولن يتم تحميلها:\n\n{1}{2}".format(
                    batch.name, shown, extra
                ),
            )
            self._append_log(
                "تحذير باقة ({0}): {1} ملف مفقود/تم نقله.".format(
                    batch.name, len(missing_paths)
                )
            )

        if not valid_items:
            QMessageBox.warning(
                self,
                "لا توجد ملفات صالحة",
                "لم يتم العثور على أي ملف موجود من الباقة ({0}).".format(batch.name),
            )
            return

        if replace_queue:
            self._on_clear_all()

        self.progress_bar.setRange(0, 0)
        self.progress_bar.setFormat("جاري تحميل ملفات الباقة ({0})...".format(batch.name))

        self._scan_worker = FileScanWorker(
            paths=[],
            default_duplex=str(self.global_duplex_combo.currentData() or DUPLEX_LONG),
            default_color=str(self.global_color_combo.currentData() or COLOR_BW),
            default_copies=int(self.global_copies_spin.value()),
            default_scaling=SCALING_FIT,
            batch_items=valid_items,
            copies_override=unified_copies,
            parent=self,
        )
        self._scan_worker.files_ready.connect(self._on_files_scanned)
        self._scan_worker.scan_warning.connect(self._on_scan_warning)
        self._scan_worker.start()

        copies_note = (
            " (بعد توحيد النسخ إلى {0})".format(unified_copies)
            if unified_copies is not None
            else ""
        )
        self._append_log(
            "فتح الباقة ({0}): تحميل {1} ملف{2}.".format(
                batch.name, len(valid_items), copies_note
            )
        )

    # ------------------------------------------------------------------
    # Queue Management & File Scanning
    # ------------------------------------------------------------------
    def _on_add_files(self) -> None:
        if self._is_printing:
            return
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "اختر ملفات للطباعة",
            "",
            "الملفات المدعومة (*.pdf *.docx *.jpg *.jpeg *.png);;"
            "ملفات PDF (*.pdf);;ملفات Word (*.docx);;صور (*.jpg *.jpeg *.png)",
        )
        if files:
            self._enqueue_paths(files)

    def _on_add_folder(self) -> None:
        if self._is_printing:
            return
        folder = QFileDialog.getExistingDirectory(
            self,
            "اختر مجلداً لتحميل جميع الملفات بداخله",
            "",
        )
        if folder:
            self._enqueue_paths([folder])

    def _enqueue_paths(self, paths: List[str]) -> None:
        if self._is_printing or not paths:
            return
        if self._scan_worker is not None and self._scan_worker.isRunning():
            QMessageBox.information(
                self,
                "جاري التحميل",
                "يتم حالياً قراءة الملفات السابقة، يرجى الانتظار لحظة.",
            )
            return

        self.progress_bar.setRange(0, 0)
        self.progress_bar.setFormat("جاري قراءة الملفات وحساب الصفحات...")

        duplex = str(self.global_duplex_combo.currentData() or DUPLEX_LONG)
        color = str(self.global_color_combo.currentData() or COLOR_BW)
        copies = int(self.global_copies_spin.value())
        split_cover = bool(self.global_split_cover_checkbox.isChecked())
        paper_size = normalize_paper_size(self.global_paper_size_combo.currentData())
        pages_per_sheet = normalize_pages_per_sheet(
            self.global_pages_per_sheet_combo.currentData()
        )
        n_up_rtl = bool(self.n_up_rtl_checkbox.isChecked())
        ok_rng, norm_rng, _rng_err = validate_page_range(self.global_page_range_edit.text())
        default_page_range = norm_rng if ok_rng else ""

        self._scan_worker = FileScanWorker(
            paths=paths,
            default_duplex=duplex,
            default_color=color,
            default_copies=copies,
            default_scaling=SCALING_FIT,
            default_split_cover=split_cover,
            default_preset_id=self._active_preset_id,
            default_page_range=default_page_range,
            default_paper_size=paper_size,
            default_pages_per_sheet=pages_per_sheet,
            default_n_up_rtl=n_up_rtl,
            parent=self,
        )
        self._scan_worker.files_ready.connect(self._on_files_scanned)
        self._scan_worker.scan_warning.connect(self._on_scan_warning)
        self._scan_worker.start()

    def _on_scan_warning(self, msg: str) -> None:
        self._append_log("تنبيه تحميل ملفات: " + msg)

    def _on_files_scanned(self, new_jobs: List[PrintJob]) -> None:
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("جاهز للطباعة")

        if not new_jobs:
            return

        for job in new_jobs:
            self._jobs.append(job)
            self._jobs_by_id[job.job_id] = job
            self._append_job_to_table(job)

        self._append_log("تمت إضافة {0} ملف إلى قائمة الطباعة.".format(len(new_jobs)))
        self._update_header_summary()
        self._update_balance_preview()

    def _create_centered_checkbox_cell(
        self,
        checked: bool,
        tooltip: str,
        callback,
    ) -> QWidget:
        container = QWidget()
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setAlignment(Qt.AlignCenter)
        cb = QCheckBox()
        cb.setChecked(checked)
        cb.setToolTip(tooltip)
        cb.stateChanged.connect(callback)
        layout.addWidget(cb)
        container.setProperty("innerCheckBox", cb)
        return container

    def _style_page_range_edit(
        self,
        edit: QLineEdit,
        is_valid: bool,
        error_text: str = "",
    ) -> None:
        if is_valid:
            edit.setStyleSheet("")
            edit.setToolTip(
                "اتركه فارغاً لطباعة كل الصفحات، أو أدخل نطاقاً مثل: 1-36 أو 5 أو 1-5,10-12"
            )
        else:
            edit.setStyleSheet(
                "border: 2px solid #DC2626; background-color: #FEF2F2; color: #991B1B;"
            )
            edit.setToolTip(error_text)

    def _append_job_to_table(self, job: PrintJob) -> None:
        row = self.queue_table.rowCount()
        self.queue_table.insertRow(row)

        # Col 0: Index (stores job_id in UserRole)
        idx_item = QTableWidgetItem(str(row + 1))
        idx_item.setTextAlignment(Qt.AlignCenter)
        idx_item.setData(Qt.UserRole, job.job_id)
        self.queue_table.setItem(row, COL_INDEX, idx_item)

        # Col 1: File Name
        name_item = QTableWidgetItem(job.file_name)
        name_item.setToolTip(job.file_path)
        self.queue_table.setItem(row, COL_NAME, name_item)

        # Col 2: File Type
        type_item = QTableWidgetItem(job.file_type)
        type_item.setTextAlignment(Qt.AlignCenter)
        self.queue_table.setItem(row, COL_TYPE, type_item)

        # Col 3: Page Count
        pages_text = self._format_pages_cell(job.page_count, job.page_count_exact)
        pages_item = QTableWidgetItem(pages_text)
        pages_item.setTextAlignment(Qt.AlignCenter)
        self.queue_table.setItem(row, COL_PAGES, pages_item)

        # Col 4: Page Range LineEdit (empty = all pages)
        range_edit = QLineEdit()
        range_edit.setPlaceholderText("الكل")
        range_edit.setAlignment(Qt.AlignCenter)
        range_edit.setText(job.page_range)
        max_p = job.page_count if (job.page_count > 0 and job.page_count_exact) else None
        ok_rng, _norm, rng_err = validate_page_range(job.page_range, max_pages=max_p)
        self._style_page_range_edit(range_edit, ok_rng, rng_err)
        range_edit.textChanged.connect(
            lambda txt, jid=job.job_id, ed=range_edit: self._on_job_page_range_changed(
                jid, txt, ed
            )
        )
        self.queue_table.setCellWidget(row, COL_PAGE_RANGE, range_edit)

        # Col 5: Paper Size ComboBox
        paper_combo = QComboBox()
        for key in PAPER_SIZE_ORDER:
            paper_combo.addItem(PAPER_SIZE_LABELS[key], key)
        p_idx = paper_combo.findData(normalize_paper_size(job.paper_size))
        if p_idx >= 0:
            paper_combo.setCurrentIndex(p_idx)
        paper_combo.currentIndexChanged.connect(
            lambda _idx, jid=job.job_id, cb=paper_combo: self._on_job_paper_size_changed(
                jid, str(cb.currentData() or PAPER_DEFAULT)
            )
        )
        self.queue_table.setCellWidget(row, COL_PAPER_SIZE, paper_combo)

        # Col 6: Pages Per Sheet ComboBox (1 صفحة / 2 في 1)
        nup_combo = QComboBox()
        for key in PAGES_PER_SHEET_ORDER:
            nup_combo.addItem(PAGES_PER_SHEET_LABELS[key], key)
        n_idx = nup_combo.findData(normalize_pages_per_sheet(job.pages_per_sheet))
        if n_idx >= 0:
            nup_combo.setCurrentIndex(n_idx)
        nup_combo.currentIndexChanged.connect(
            lambda _idx, jid=job.job_id, cb=nup_combo: self._on_job_pages_per_sheet_changed(
                jid, normalize_pages_per_sheet(cb.currentData())
            )
        )
        self.queue_table.setCellWidget(row, COL_PAGES_PER_SHEET, nup_combo)

        # Col 7: Copies SpinBox
        copies_spin = QSpinBox()
        copies_spin.setRange(1, 9999)
        copies_spin.setValue(max(1, int(job.copies)))
        copies_spin.valueChanged.connect(
            lambda val, jid=job.job_id: self._on_job_copies_changed(jid, val)
        )
        self.queue_table.setCellWidget(row, COL_COPIES, copies_spin)

        # Col 8: Duplex ComboBox
        duplex_combo = QComboBox()
        for key in (DUPLEX_SIMPLEX, DUPLEX_LONG, DUPLEX_SHORT):
            duplex_combo.addItem(DUPLEX_LABELS[key], key)
        d_idx = duplex_combo.findData(job.duplex)
        if d_idx >= 0:
            duplex_combo.setCurrentIndex(d_idx)
        duplex_combo.currentIndexChanged.connect(
            lambda _idx, jid=job.job_id, cb=duplex_combo: self._on_job_duplex_changed(
                jid, str(cb.currentData())
            )
        )
        self.queue_table.setCellWidget(row, COL_DUPLEX, duplex_combo)

        # Col 9: Color ComboBox
        color_combo = QComboBox()
        for key in (COLOR_BW, COLOR_COLOR):
            color_combo.addItem(COLOR_LABELS[key], key)
        c_idx = color_combo.findData(job.color)
        if c_idx >= 0:
            color_combo.setCurrentIndex(c_idx)
        color_combo.currentIndexChanged.connect(
            lambda _idx, jid=job.job_id, cb=color_combo: self._on_job_color_changed(
                jid, str(cb.currentData())
            )
        )
        self.queue_table.setCellWidget(row, COL_COLOR, color_combo)

        # Col 10: Auto-Split Color Cover CheckBox
        split_cell = self._create_centered_checkbox_cell(
            checked=bool(job.split_color_cover),
            tooltip="فصل صفحة 1 ألوان (وش واحد) والباقي أبيض وأسود (وش وضهر)",
            callback=lambda state, jid=job.job_id: self._on_job_split_cover_changed(
                jid, state == Qt.Checked
            ),
        )
        self.queue_table.setCellWidget(row, COL_SPLIT_COVER, split_cell)

        # Col 11: Assigned Printer ComboBox
        printer_combo = QComboBox()
        self._populate_job_printer_combo(printer_combo, job.assigned_printer)
        printer_combo.currentIndexChanged.connect(
            lambda _idx, jid=job.job_id, cb=printer_combo: self._on_job_printer_changed(
                jid, str(cb.currentData())
            )
        )
        self.queue_table.setCellWidget(row, COL_PRINTER, printer_combo)

        # Col 12: Status
        status_item = QTableWidgetItem(job.status)
        status_item.setTextAlignment(Qt.AlignCenter)
        self.queue_table.setItem(row, COL_STATUS, status_item)
        self._style_status_cell(row, job.status, job.error_message)

    def _populate_job_printer_combo(self, combo: QComboBox, current_value: str) -> None:
        combo.blockSignals(True)
        try:
            combo.clear()
            combo.addItem(AUTO_PRINTER_LABEL, AUTO_PRINTER)
            for pinfo in self._printers:
                if pinfo.is_healthy:
                    combo.addItem(pinfo.name, pinfo.name)
                else:
                    combo.addItem("✖ {0} ({1})".format(pinfo.name, pinfo.status_text), pinfo.name)
            idx = combo.findData(current_value)
            if idx >= 0:
                combo.setCurrentIndex(idx)
            else:
                combo.setCurrentIndex(0)
        finally:
            combo.blockSignals(False)

    def _refresh_all_job_printer_combos(self) -> None:
        for row in range(self.queue_table.rowCount()):
            job = self._get_job_at_row(row)
            combo = self.queue_table.cellWidget(row, COL_PRINTER)
            if job is not None and isinstance(combo, QComboBox):
                self._populate_job_printer_combo(combo, job.assigned_printer)

    def _format_pages_cell(self, pages: int, is_exact: bool) -> str:
        if pages <= 0:
            return "-"
        return str(pages) if is_exact else "~{0}".format(pages)

    def _find_row_by_job_id(self, job_id: str) -> int:
        for row in range(self.queue_table.rowCount()):
            item = self.queue_table.item(row, COL_INDEX)
            if item is not None and item.data(Qt.UserRole) == job_id:
                return row
        return -1

    def _get_job_at_row(self, row: int) -> Optional[PrintJob]:
        item = self.queue_table.item(row, COL_INDEX)
        if item is None:
            return None
        jid = item.data(Qt.UserRole)
        return self._jobs_by_id.get(str(jid))

    def _get_selected_row_indices(self) -> List[int]:
        selection = self.queue_table.selectionModel()
        if selection is None:
            return []
        return sorted(set(index.row() for index in selection.selectedRows()))

    def _sync_job_row_widgets(self, job: PrintJob) -> None:
        row = self._find_row_by_job_id(job.job_id)
        if row < 0:
            return

        range_edit = self.queue_table.cellWidget(row, COL_PAGE_RANGE)
        if isinstance(range_edit, QLineEdit):
            range_edit.blockSignals(True)
            range_edit.setText(job.page_range)
            max_p = job.page_count if (job.page_count > 0 and job.page_count_exact) else None
            ok_rng, _norm, rng_err = validate_page_range(job.page_range, max_pages=max_p)
            self._style_page_range_edit(range_edit, ok_rng, rng_err)
            range_edit.blockSignals(False)

        paper_combo = self.queue_table.cellWidget(row, COL_PAPER_SIZE)
        if isinstance(paper_combo, QComboBox):
            paper_combo.blockSignals(True)
            idx = paper_combo.findData(normalize_paper_size(job.paper_size))
            if idx >= 0:
                paper_combo.setCurrentIndex(idx)
            paper_combo.blockSignals(False)

        nup_combo = self.queue_table.cellWidget(row, COL_PAGES_PER_SHEET)
        if isinstance(nup_combo, QComboBox):
            nup_combo.blockSignals(True)
            idx = nup_combo.findData(normalize_pages_per_sheet(job.pages_per_sheet))
            if idx >= 0:
                nup_combo.setCurrentIndex(idx)
            nup_combo.blockSignals(False)

        copies_spin = self.queue_table.cellWidget(row, COL_COPIES)
        if isinstance(copies_spin, QSpinBox):
            copies_spin.blockSignals(True)
            copies_spin.setValue(max(1, int(job.copies)))
            copies_spin.blockSignals(False)

        duplex_combo = self.queue_table.cellWidget(row, COL_DUPLEX)
        if isinstance(duplex_combo, QComboBox):
            duplex_combo.blockSignals(True)
            idx = duplex_combo.findData(job.duplex)
            if idx >= 0:
                duplex_combo.setCurrentIndex(idx)
            duplex_combo.blockSignals(False)

        color_combo = self.queue_table.cellWidget(row, COL_COLOR)
        if isinstance(color_combo, QComboBox):
            color_combo.blockSignals(True)
            idx = color_combo.findData(job.color)
            if idx >= 0:
                color_combo.setCurrentIndex(idx)
            color_combo.blockSignals(False)

        split_container = self.queue_table.cellWidget(row, COL_SPLIT_COVER)
        if split_container is not None:
            cb = split_container.property("innerCheckBox")
            if isinstance(cb, QCheckBox):
                cb.blockSignals(True)
                cb.setChecked(bool(job.split_color_cover))
                cb.blockSignals(False)

        printer_combo = self.queue_table.cellWidget(row, COL_PRINTER)
        if isinstance(printer_combo, QComboBox):
            printer_combo.blockSignals(True)
            if job.status == STATUS_WAITING:
                printer_combo.setItemText(0, AUTO_PRINTER_LABEL)
                printer_combo.setToolTip("")
            idx = printer_combo.findData(job.assigned_printer)
            if idx >= 0:
                printer_combo.setCurrentIndex(idx)
            printer_combo.blockSignals(False)

        self._style_status_cell(row, job.status, job.error_message)

    def _refresh_reset_row_ui(self, job: PrintJob) -> None:
        """Refresh status cell and auto-printer label after resetting a job to STATUS_WAITING."""
        row = self._find_row_by_job_id(job.job_id)
        if row < 0:
            return
        printer_combo = self.queue_table.cellWidget(row, COL_PRINTER)
        if isinstance(printer_combo, QComboBox):
            printer_combo.setItemText(0, AUTO_PRINTER_LABEL)
            printer_combo.setToolTip("")
        self._style_status_cell(row, job.status, job.error_message)

    def _style_status_cell(self, row: int, status: str, detail: str = "") -> None:
        item = self.queue_table.item(row, COL_STATUS)
        if item is None:
            return
        item.setText(status)
        item.setToolTip(detail or status)

        if status == STATUS_DONE:
            item.setBackground(QBrush(QColor("#DCFCE7")))
            item.setForeground(QBrush(QColor("#166534")))
        elif status == STATUS_PRINTING:
            item.setBackground(QBrush(QColor("#DBEAFE")))
            item.setForeground(QBrush(QColor("#1E40AF")))
        elif status in (STATUS_CONVERTING, STATUS_OPTIMIZING):
            item.setBackground(QBrush(QColor("#FEF3C7")))
            item.setForeground(QBrush(QColor("#92400E")))
        elif status == STATUS_ERROR:
            item.setBackground(QBrush(QColor("#FEE2E2")))
            item.setForeground(QBrush(QColor("#991B1B")))
        elif status == STATUS_CANCELLED:
            item.setBackground(QBrush(QColor("#E2E8F0")))
            item.setForeground(QBrush(QColor("#475569")))
        else:
            item.setBackground(QBrush(QColor("#F8FAFC")))
            item.setForeground(QBrush(QColor("#334155")))

    def _renumber_rows(self) -> None:
        for row in range(self.queue_table.rowCount()):
            item = self.queue_table.item(row, COL_INDEX)
            if item is not None:
                item.setText(str(row + 1))

    # Per-file widget callbacks (auto-reset STATUS_DONE -> STATUS_WAITING on edit)
    def _on_job_page_range_changed(
        self,
        job_id: str,
        text: str,
        edit: QLineEdit,
    ) -> None:
        job = self._jobs_by_id.get(job_id)
        if job is None:
            return
        job.page_range = text.strip()
        if reset_job_if_done(job):
            self._refresh_reset_row_ui(job)
        max_p = job.page_count if (job.page_count > 0 and job.page_count_exact) else None
        is_valid, _norm, err_msg = validate_page_range(job.page_range, max_pages=max_p)
        self._style_page_range_edit(edit, is_valid, err_msg)
        self._update_header_summary()
        self._update_balance_preview()

    def _on_job_paper_size_changed(self, job_id: str, paper_size: str) -> None:
        job = self._jobs_by_id.get(job_id)
        if job is None:
            return
        job.paper_size = normalize_paper_size(paper_size)
        if reset_job_if_done(job):
            self._refresh_reset_row_ui(job)
            self._update_balance_preview()

    def _on_job_pages_per_sheet_changed(self, job_id: str, pages_per_sheet: int) -> None:
        job = self._jobs_by_id.get(job_id)
        if job is None:
            return
        job.pages_per_sheet = normalize_pages_per_sheet(pages_per_sheet)
        job.n_up_rtl = bool(self.n_up_rtl_checkbox.isChecked())
        if reset_job_if_done(job):
            self._refresh_reset_row_ui(job)
        self._update_header_summary()
        self._update_balance_preview()

    def _on_job_copies_changed(self, job_id: str, value: int) -> None:
        job = self._jobs_by_id.get(job_id)
        if job is None:
            return
        job.copies = max(1, int(value))
        if reset_job_if_done(job):
            self._refresh_reset_row_ui(job)
        self._update_header_summary()
        self._update_balance_preview()

    def _on_job_duplex_changed(self, job_id: str, duplex: str) -> None:
        job = self._jobs_by_id.get(job_id)
        if job is None:
            return
        job.duplex = duplex
        if reset_job_if_done(job):
            self._refresh_reset_row_ui(job)
            self._update_balance_preview()

    def _on_job_color_changed(self, job_id: str, color: str) -> None:
        job = self._jobs_by_id.get(job_id)
        if job is None:
            return
        job.color = color
        if reset_job_if_done(job):
            self._refresh_reset_row_ui(job)
            self._update_balance_preview()

    def _on_job_split_cover_changed(self, job_id: str, enabled: bool) -> None:
        job = self._jobs_by_id.get(job_id)
        if job is None:
            return
        job.split_color_cover = bool(enabled)
        if reset_job_if_done(job):
            self._refresh_reset_row_ui(job)
        self._update_balance_preview()

    def _on_job_printer_changed(self, job_id: str, printer_name: str) -> None:
        job = self._jobs_by_id.get(job_id)
        if job is None:
            return
        job.assigned_printer = printer_name or AUTO_PRINTER
        if reset_job_if_done(job):
            self._refresh_reset_row_ui(job)
        self._update_balance_preview()

    def _on_optimizer_toggled(self) -> None:
        self._config.optimize_heavy_pdfs = bool(self.optimize_pdf_checkbox.isChecked())
        self._config_manager.save(self._config)

    def _on_n_up_rtl_toggled(self) -> None:
        rtl = bool(self.n_up_rtl_checkbox.isChecked())
        self._config.n_up_rtl = rtl
        self._config_manager.save(self._config)
        for job in self._jobs:
            job.n_up_rtl = rtl

    def _apply_global_settings(self, selected_only: bool) -> None:
        if self._is_printing:
            return
        raw_range = self.global_page_range_edit.text().strip()
        is_valid_range, norm_range, range_err = validate_page_range(raw_range)
        if not is_valid_range:
            QMessageBox.warning(
                self,
                "نطاق صفحات غير صالح",
                range_err,
            )
            self.global_page_range_edit.setFocus()
            return

        copies = int(self.global_copies_spin.value())
        duplex = str(self.global_duplex_combo.currentData() or DUPLEX_LONG)
        color = str(self.global_color_combo.currentData() or COLOR_BW)
        paper_size = normalize_paper_size(self.global_paper_size_combo.currentData())
        pages_per_sheet = normalize_pages_per_sheet(
            self.global_pages_per_sheet_combo.currentData()
        )
        n_up_rtl = bool(self.n_up_rtl_checkbox.isChecked())
        split_cover = bool(self.global_split_cover_checkbox.isChecked())

        if selected_only:
            rows = self._get_selected_row_indices()
            targets = [self._get_job_at_row(r) for r in rows]
        else:
            targets = list(self._jobs)

        for job in targets:
            if job is None:
                continue
            job.copies = copies
            job.duplex = duplex
            job.color = color
            job.paper_size = paper_size
            job.pages_per_sheet = pages_per_sheet
            job.n_up_rtl = n_up_rtl
            job.split_color_cover = split_cover
            job.page_range = norm_range
            reset_job_if_done(job)
            self._sync_job_row_widgets(job)

        self._update_header_summary()
        self._update_balance_preview()

    def _on_requeue_jobs(self) -> None:
        if self._is_printing or not self._jobs:
            return
        selected_rows = self._get_selected_row_indices()
        selected_ids: List[str] = []
        for row in selected_rows:
            job = self._get_job_at_row(row)
            if job is not None:
                selected_ids.append(job.job_id)

        reset_list = requeue_jobs(self._jobs, selected_ids if selected_ids else None)
        if not reset_list:
            self._append_log("لا توجد ملفات مكتملة أو ملغاة لإعادتها إلى الانتظار.")
            return

        for job in reset_list:
            self._refresh_reset_row_ui(job)

        self._update_balance_preview()
        self._append_log(
            "تمت إعادة {0} ملف إلى حالة الانتظار (جاهز لإعادة الطباعة بـ F5).".format(
                len(reset_list)
            )
        )

    def _on_remove_selected(self) -> None:
        if self._is_printing:
            return
        rows = sorted(self._get_selected_row_indices(), reverse=True)
        for row in rows:
            job = self._get_job_at_row(row)
            if job is not None:
                self._jobs = [j for j in self._jobs if j.job_id != job.job_id]
                self._jobs_by_id.pop(job.job_id, None)
                cleanup_files([job.temp_pdf_path, job.cover_pdf_path, job.body_pdf_path])
            self.queue_table.removeRow(row)
        self._renumber_rows()
        self._update_header_summary()
        self._update_balance_preview()

    def _on_clear_done(self) -> None:
        if self._is_printing:
            return
        for row in range(self.queue_table.rowCount() - 1, -1, -1):
            job = self._get_job_at_row(row)
            if job is not None and job.status == STATUS_DONE:
                self._jobs = [j for j in self._jobs if j.job_id != job.job_id]
                self._jobs_by_id.pop(job.job_id, None)
                self.queue_table.removeRow(row)
        self._renumber_rows()
        self._update_header_summary()
        self._update_balance_preview()

    def _on_clear_all(self) -> None:
        if self._is_printing or not self._jobs:
            return
        for job in self._jobs:
            cleanup_files([job.temp_pdf_path, job.cover_pdf_path, job.body_pdf_path])
        self._jobs.clear()
        self._jobs_by_id.clear()
        self.queue_table.setRowCount(0)
        self._update_header_summary()
        self._update_balance_preview()

    # ------------------------------------------------------------------
    # Printers & Live Health Monitoring
    # ------------------------------------------------------------------
    def _on_auto_refresh_timer(self) -> None:
        if not self._is_printing:
            self._refresh_printers()

    def _refresh_printers(self) -> None:
        if self._refresh_worker is not None and self._refresh_worker.isRunning():
            return
        self._refresh_worker = PrinterRefreshWorker(self._printer_manager, parent=self)
        self._refresh_worker.printers_loaded.connect(self._on_printers_loaded)
        self._refresh_worker.start()

    def _on_printers_loaded(self, printers: List[PrinterInfo]) -> None:
        previously_selected = set(self._selected_printer_names)
        first_load = len(self._printers) == 0

        self._printers = list(printers)
        self._printers_by_name = {p.name: p for p in printers}

        self._updating_printer_list = True
        try:
            self.printers_list.clear()

            if not printers:
                msg = (
                    "لا توجد طابعات مثبتة على الجهاز"
                    if self._printer_manager.is_win32_available()
                    else "وحدة win32print تعمل على نظام ويندوز فقط"
                )
                placeholder = QListWidgetItem(msg)
                placeholder.setFlags(Qt.NoItemFlags)
                self.printers_list.addItem(placeholder)
                self._selected_printer_names = []
            else:
                new_selected: List[str] = []
                for pinfo in printers:
                    queue_note = (
                        " | بالانتظار: {0}".format(pinfo.jobs_in_queue)
                        if pinfo.jobs_in_queue > 0
                        else ""
                    )
                    if pinfo.is_healthy:
                        text = "● {0}\n   الحالة: {1}{2}".format(
                            pinfo.name, pinfo.status_text, queue_note
                        )
                    else:
                        text = "✖ {0}\n   الحالة: {1}{2}".format(
                            pinfo.name, pinfo.status_text, queue_note
                        )

                    item = QListWidgetItem(text)
                    item.setData(Qt.UserRole, pinfo.name)
                    item.setToolTip(
                        "الطابعة: {0}\nالتعريف: {1}\nالمنفذ: {2}\nالحالة: {3}".format(
                            pinfo.name,
                            pinfo.driver_name or "-",
                            pinfo.port_name or "-",
                            pinfo.status_text,
                        )
                    )

                    if pinfo.is_healthy:
                        item.setFlags(
                            Qt.ItemIsEnabled
                            | Qt.ItemIsSelectable
                            | Qt.ItemIsUserCheckable
                        )
                        item.setBackground(QBrush(QColor("#F0FDF4")))
                        item.setForeground(QBrush(QColor("#14532D")))

                        should_check = pinfo.name in previously_selected
                        if first_load and not previously_selected:
                            if self._config.default_bw_printers:
                                should_check = pinfo.name in self._config.default_bw_printers
                            else:
                                should_check = pinfo.is_default

                        item.setCheckState(Qt.Checked if should_check else Qt.Unchecked)
                        if should_check:
                            new_selected.append(pinfo.name)
                    else:
                        # Highlight offline/error printers in red and disable selection
                        item.setFlags(Qt.ItemIsSelectable)
                        item.setCheckState(Qt.Unchecked)
                        item.setBackground(QBrush(QColor("#FEE2E2")))
                        item.setForeground(QBrush(QColor("#991B1B")))

                    self.printers_list.addItem(item)

                if first_load and not new_selected:
                    for idx in range(self.printers_list.count()):
                        it = self.printers_list.item(idx)
                        pname = it.data(Qt.UserRole)
                        if pname and self._printers_by_name[pname].is_healthy:
                            it.setCheckState(Qt.Checked)
                            new_selected.append(pname)
                            break

                self._selected_printer_names = new_selected
        finally:
            self._updating_printer_list = False

        self._refresh_all_job_printer_combos()
        self._update_balance_preview()

    def _on_printer_item_changed(self, item: QListWidgetItem) -> None:
        if self._updating_printer_list:
            return
        pname = item.data(Qt.UserRole)
        if not pname:
            return
        pinfo = self._printers_by_name.get(str(pname))
        if pinfo is not None and not pinfo.is_healthy and item.checkState() == Qt.Checked:
            self._updating_printer_list = True
            item.setCheckState(Qt.Unchecked)
            self._updating_printer_list = False
            return

        selected: List[str] = []
        for idx in range(self.printers_list.count()):
            it = self.printers_list.item(idx)
            name = it.data(Qt.UserRole)
            if name and it.checkState() == Qt.Checked:
                selected.append(str(name))
        self._selected_printer_names = selected
        self._update_balance_preview()

    def _select_all_healthy_printers(self) -> None:
        if self._is_printing:
            return
        self._updating_printer_list = True
        selected: List[str] = []
        try:
            for idx in range(self.printers_list.count()):
                item = self.printers_list.item(idx)
                pname = item.data(Qt.UserRole)
                if pname and pname in self._printers_by_name and self._printers_by_name[pname].is_healthy:
                    item.setCheckState(Qt.Checked)
                    selected.append(str(pname))
            self._selected_printer_names = selected
        finally:
            self._updating_printer_list = False
        self._update_balance_preview()

    def _on_balancing_options_changed(self) -> None:
        self._config.enable_page_balancing = self.page_balance_checkbox.isChecked()
        self._config.enable_copy_splitting = self.copy_split_checkbox.isChecked()
        self._config_manager.save(self._config)
        self._update_balance_preview()

    # ------------------------------------------------------------------
    # Summary & Load-Balance Preview
    # ------------------------------------------------------------------
    def _update_header_summary(self) -> None:
        total_files = len(self._jobs)
        unique_pages = sum(j.page_count for j in self._jobs if j.page_count > 0)
        total_impressions = sum(j.total_pages for j in self._jobs if j.page_count > 0)
        self.header_stats_label.setText(
            "الملفات: {0}  |  الصفحات: {1}  |  إجمالي الطباعة بالنسخ: {2} صفحة".format(
                total_files, unique_pages, total_impressions
            )
        )

    def _update_balance_preview(self) -> None:
        pending_jobs = [j for j in self._jobs if j.status != STATUS_DONE]
        if not pending_jobs:
            self.balance_preview_label.setText("لا توجد ملفات في انتظار الطباعة حالياً.")
            return

        healthy_set = {p.name for p in self._printers if p.is_healthy}
        plan = build_dispatch_plan(
            jobs=pending_jobs,
            selected_printers=self._selected_printer_names,
            healthy_printers=healthy_set if self._printers else None,
            enable_page_balancing=self.page_balance_checkbox.isChecked(),
            enable_copy_splitting=self.copy_split_checkbox.isChecked(),
            color_printers=self._config.default_color_printers,
            bw_printers=self._config.default_bw_printers,
        )

        if not plan.tasks and not plan.skipped_jobs:
            self.balance_preview_label.setText(
                "يرجى اختيار طابعة واحدة جاهزة على الأقل لبدء الطباعة."
            )
            return

        lines = ["معاينة توزيع الأحمال المتوقع:"]
        for pname, pages in plan.printer_loads.items():
            tcount = plan.printer_job_counts.get(pname, 0)
            lines.append("• {0}: {1} صفحة ({2} مهمة)".format(pname, pages, tcount))
        if plan.skipped_jobs:
            first_reason = next(iter(plan.skipped_jobs.values()))
            lines.append(
                "تنبيه ({0} ملف): {1}".format(len(plan.skipped_jobs), first_reason)
            )
        self.balance_preview_label.setText("\n".join(lines))

    # ------------------------------------------------------------------
    # Offline License Guard & UI Banner
    # ------------------------------------------------------------------
    @staticmethod
    def _repolish_widget(widget: QWidget) -> None:
        style = widget.style()
        if style is not None:
            style.unpolish(widget)
            style.polish(widget)
            widget.update()

    def _refresh_license_status(self, auto_prompt: bool = False) -> LicenseStatus:
        status = self._license_manager.check_license()
        self._license_status = status

        self.license_badge_label.setText(status.header_badge_text)
        self.license_badge_label.setToolTip(status.message)

        if status.is_valid and not status.is_warning:
            self.license_badge_label.setObjectName("LicenseBadgeActive")
            self.license_banner.setVisible(False)
        elif status.is_valid and status.is_warning:
            self.license_badge_label.setObjectName("LicenseBadgeWarn")
            self.license_banner.setObjectName("LicenseWarningBanner")
            self.license_banner_label.setObjectName("LicenseBannerTextWarn")
            self.license_banner_label.setText(
                "تنبيه: يتبقى {0} يوم فقط على انتهاء الترخيص (تاريخ الانتهاء: {1}) — {2}".format(
                    status.days_remaining,
                    status.expiry_date,
                    SUPPORT_WHATSAPP_BADGE,
                )
            )
            self.license_banner.setVisible(True)
            self._repolish_widget(self.license_banner)
            self._repolish_widget(self.license_banner_label)
        else:
            self.license_badge_label.setObjectName("LicenseBadgeError")
            self.license_banner.setObjectName("LicenseExpiredBanner")
            self.license_banner_label.setObjectName("LicenseBannerTextError")
            self.license_banner_label.setText(
                "{0} — {1}".format(status.message, SUPPORT_WHATSAPP_BADGE)
            )
            self.license_banner.setVisible(True)
            self._repolish_widget(self.license_banner)
            self._repolish_widget(self.license_banner_label)

        self._repolish_widget(self.license_badge_label)

        if not self._is_printing:
            self.start_print_btn.setEnabled(bool(status.is_valid))

        if auto_prompt and not status.is_valid:
            self._open_license_dialog()
        return status

    def _on_periodic_license_check(self) -> None:
        if not self._is_printing:
            self._refresh_license_status(auto_prompt=False)

    def _open_license_dialog(self) -> None:
        if self._is_printing:
            return
        dlg = LicenseDialog(license_manager=self._license_manager, parent=self)
        dlg.exec_()
        status = self._refresh_license_status(auto_prompt=False)
        self._append_log("حالة الترخيص: {0}".format(status.header_badge_text))

    # ------------------------------------------------------------------
    # Printing Execution
    # ------------------------------------------------------------------
    def _on_start_print(self) -> None:
        if self._is_printing:
            return

        # Re-verify license & anti-clock-rollback before allowing any print batch
        lic_status = self._refresh_license_status(auto_prompt=False)
        if not lic_status.is_valid:
            self._open_license_dialog()
            return

        pending_jobs = [
            j
            for j in self._jobs
            if j.status in (STATUS_WAITING, STATUS_ERROR, STATUS_CANCELLED)
        ]
        if not pending_jobs:
            QMessageBox.information(
                self,
                "قائمة الطباعة",
                "لا توجد ملفات في انتظار الطباعة. أضف ملفات أو أعد تحميل القائمة.",
            )
            return

        if not self._printer_manager.is_sumatra_available():
            QMessageBox.critical(
                self,
                "SumatraPDF غير موجود",
                "لم يتم العثور على SumatraPDF.exe في المسار:\n{0}\n\n"
                "يرجى وضع النسخة المحمولة (32-bit Portable) داخل مجلد bin/ "
                "أو ضبط المسار من نافذة الإعدادات.".format(
                    self._printer_manager.sumatra_path
                ),
            )
            return

        # Validate page_range on all pending jobs before starting
        invalid_ranges: List[str] = []
        for job in pending_jobs:
            max_p = job.page_count if (job.page_count > 0 and job.page_count_exact) else None
            ok_rng, norm_rng, rng_err = validate_page_range(job.page_range, max_pages=max_p)
            if not ok_rng:
                invalid_ranges.append("• {0}: {1}".format(job.file_name, rng_err))
            else:
                job.page_range = norm_rng
        if invalid_ranges:
            QMessageBox.warning(
                self,
                "خطأ في نطاق الصفحات",
                "يرجى تصحيح نطاق الصفحات قبل بدء الطباعة:\n\n" + "\n".join(invalid_ranges[:10]),
            )
            return

        # Pre-check Color printer availability if any multi-page job splits cover & includes page 1
        needs_color_cover = False
        for j in pending_jobs:
            if j.split_color_cover and (j.page_count >= 2 or not j.page_count_exact):
                inc_p1, _br, _bc = shift_page_range_for_body(
                    j.page_range, max(2, j.page_count)
                )
                if inc_p1:
                    needs_color_cover = True
                    break

        healthy_color = [
            p
            for p in self._config.default_color_printers
            if p in self._printers_by_name and self._printers_by_name[p].is_healthy
        ]
        if needs_color_cover and not healthy_color:
            QMessageBox.warning(
                self,
                "طابعة الألوان غير مهيأة لفصل الغلاف",
                "تم تفعيل خيار (فصل صفحة 1 ألوان والباقي أبيض وأسود)، "
                "ولكن لا توجد طابعة ألوان متصلة ومحددة في إعدادات الفرع.\n\n"
                "يرجى فتح (الإعدادات والطابعات) وتحديد طابعة الألوان الافتراضية أولاً.",
            )
            return

        needs_auto = any(
            j.assigned_printer == AUTO_PRINTER and not j.split_color_cover
            for j in pending_jobs
        )
        healthy_selected = [
            p
            for p in self._selected_printer_names
            if p in self._printers_by_name and self._printers_by_name[p].is_healthy
        ]
        if needs_auto and not healthy_selected:
            QMessageBox.warning(
                self,
                "لم يتم اختيار طابعة جاهزة",
                "يرجى تحديد طابعة واحدة جاهزة (خضراء) على الأقل من قائمة الطابعات.",
            )
            return

        for job in pending_jobs:
            job.status = STATUS_WAITING
            job.error_message = ""
            row = self._find_row_by_job_id(job.job_id)
            if row >= 0:
                self._style_status_cell(row, STATUS_WAITING, "")

        self._set_printing_state(True)
        self.progress_bar.setRange(0, max(1, len(pending_jobs)))
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("جاري التجهيز والطباعة... %p%")

        self._print_worker = PrintBatchWorker(
            jobs=pending_jobs,
            selected_printers=healthy_selected,
            printer_manager=self._printer_manager,
            temp_dir=self._config.resolve_temp_dir(),
            soffice_path=self._config.soffice_path,
            max_workers=self._config.max_workers,
            enable_page_balancing=self.page_balance_checkbox.isChecked(),
            enable_copy_splitting=self.copy_split_checkbox.isChecked(),
            auto_clean_temp=self._config.auto_clean_temp,
            optimize_heavy_pdfs=self.optimize_pdf_checkbox.isChecked(),
            optimize_dpi=self._config.optimize_dpi,
            default_color_printers=self._config.default_color_printers,
            default_bw_printers=self._config.default_bw_printers,
            auto_tray_bin=self._config.auto_tray_bin,
            parent=self,
        )
        self._print_worker.job_status_changed.connect(self._on_worker_job_status)
        self._print_worker.job_pages_updated.connect(self._on_worker_job_pages)
        self._print_worker.job_routing_updated.connect(self._on_worker_job_routing)
        self._print_worker.progress_updated.connect(self._on_worker_progress)
        self._print_worker.log_message.connect(self._append_log)
        self._print_worker.batch_finished.connect(self._on_worker_batch_finished)
        self._print_worker.start()

    def _on_cancel_print(self) -> None:
        if self._print_worker is not None and self._print_worker.isRunning():
            self._print_worker.request_cancel()
            self.stop_print_btn.setEnabled(False)
            self._append_log("جاري إلغاء المهام المتبقية...")

    def _set_printing_state(self, printing: bool) -> None:
        self._is_printing = printing
        license_ok = bool(self._license_status is not None and self._license_status.is_valid)
        self.start_print_btn.setEnabled((not printing) and license_ok)
        self.stop_print_btn.setEnabled(printing)
        self.add_files_btn.setEnabled(not printing)
        self.add_folder_btn.setEnabled(not printing)
        self.save_batch_btn.setEnabled(not printing)
        self.open_batch_btn.setEnabled(not printing)
        self.remove_selected_btn.setEnabled(not printing)
        self.clear_done_btn.setEnabled(not printing)
        self.requeue_btn.setEnabled(not printing)
        self.clear_all_btn.setEnabled(not printing)
        self.apply_all_btn.setEnabled(not printing)
        self.apply_selected_btn.setEnabled(not printing)
        self.global_paper_size_combo.setEnabled(not printing)
        self.global_pages_per_sheet_combo.setEnabled(not printing)
        self.global_page_range_edit.setEnabled(not printing)
        self.optimize_pdf_checkbox.setEnabled(not printing)
        self.global_split_cover_checkbox.setEnabled(not printing)
        self.n_up_rtl_checkbox.setEnabled(not printing)
        self.license_btn.setEnabled(not printing)
        self.settings_btn.setEnabled(not printing)
        self.printers_list.setEnabled(not printing)

    # Worker signal handlers (always executed safely on main GUI thread)
    def _on_worker_job_status(self, job_id: str, status: str, detail: str) -> None:
        job = self._jobs_by_id.get(job_id)
        if job is not None:
            job.status = status
            job.error_message = detail
        row = self._find_row_by_job_id(job_id)
        if row >= 0:
            self._style_status_cell(row, status, detail)

    def _on_worker_job_pages(self, job_id: str, pages: int, is_exact: bool) -> None:
        job = self._jobs_by_id.get(job_id)
        if job is not None:
            job.page_count = pages
            job.page_count_exact = is_exact
        row = self._find_row_by_job_id(job_id)
        if row >= 0:
            item = self.queue_table.item(row, COL_PAGES)
            if item is not None:
                item.setText(self._format_pages_cell(pages, is_exact))
        self._update_header_summary()

    def _on_worker_job_routing(self, job_id: str, routing_text: str) -> None:
        row = self._find_row_by_job_id(job_id)
        if row >= 0:
            combo = self.queue_table.cellWidget(row, COL_PRINTER)
            if isinstance(combo, QComboBox):
                combo.setToolTip("تم التوزيع إلى: " + routing_text)
                if combo.currentData() == AUTO_PRINTER:
                    combo.setItemText(0, "تلقائي: " + routing_text)

    def _on_worker_progress(self, completed: int, total: int) -> None:
        self.progress_bar.setRange(0, max(1, total))
        self.progress_bar.setValue(min(completed, total))
        self.progress_bar.setFormat(
            "جاري الطباعة: {0} / {1} (%p%)".format(completed, total)
        )

    def _on_worker_batch_finished(
        self,
        done_count: int,
        error_count: int,
        cancelled_count: int,
    ) -> None:
        self._set_printing_state(False)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100 if error_count == 0 and cancelled_count == 0 else 0)
        summary = "انتهت الدفعة — تم: {0} | أخطاء: {1} | ملغي: {2}".format(
            done_count, error_count, cancelled_count
        )
        self.progress_bar.setFormat(summary)
        self._append_log(summary)
        self._refresh_printers()
        self._update_balance_preview()

        if error_count > 0:
            QMessageBox.warning(
                self,
                "اكتملت الطباعة مع وجود أخطاء",
                "{0}\n\nراجع عمود (الحالة) أو افتح (سجل التشغيل) لمعرفة سبب الخطأ.".format(
                    summary
                ),
            )

    # ------------------------------------------------------------------
    # Settings & Logs
    # ------------------------------------------------------------------
    def _open_settings(self) -> None:
        if self._is_printing:
            return
        dlg = SettingsDialog(
            config=self._config,
            available_printers=self._printers,
            parent=self,
        )
        if dlg.exec_() == QDialog.Accepted:
            self._config = dlg.get_updated_config()
            self._config_manager.save(self._config)
            self.branch_badge.setText(self._config.branch_name)
            self._printer_manager.set_sumatra_path(self._config.resolve_sumatra_path())
            self._printer_manager.set_timeout(self._config.print_timeout_seconds)
            self._rebuild_preset_buttons()
            self._refresh_printers()
            self._append_log("تم حفظ إعدادات الفرع في config.json بنجاح.")

    def _toggle_log_view(self, checked: bool) -> None:
        self.log_view.setVisible(checked)

    def _append_log(self, message: str) -> None:
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        self.log_view.appendPlainText("[{0}] {1}".format(ts, message))

    def closeEvent(self, event) -> None:  # type: ignore
        if self._is_printing and self._print_worker is not None and self._print_worker.isRunning():
            reply = QMessageBox.question(
                self,
                "طباعة قيد التنفيذ",
                "توجد مهام طباعة قيد الإرسال حالياً. هل تريد إلغاء المهام المتبقية وإغلاق البرنامج؟",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                event.ignore()
                return
            self._print_worker.request_cancel()
            self._print_worker.wait(3000)

        self._printer_timer.stop()
        self._license_timer.stop()
        if self._scan_worker is not None and self._scan_worker.isRunning():
            self._scan_worker.wait(2000)
        if self._refresh_worker is not None and self._refresh_worker.isRunning():
            self._refresh_worker.wait(2000)
        if self._config.auto_clean_temp:
            cleanup_temp_dir(self._config.resolve_temp_dir())
        event.accept()
