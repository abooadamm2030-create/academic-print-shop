# -*- coding: utf-8 -*-
"""Settings Dialog (Arabic RTL PyQt5) for branch printers, presets, and paths."""
from __future__ import annotations

import copy
import os
from typing import List, Optional
import uuid

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.config import AppConfig, get_app_dir, get_default_presets
from core.converter import cleanup_temp_dir, find_soffice_executable
from core.licensing import APP_PRODUCT_NAME, APP_VERSION, SUPPORT_WHATSAPP_BADGE
from core.models import (
    COLOR_BW,
    COLOR_COLOR,
    COLOR_LABELS,
    DUPLEX_LABELS,
    DUPLEX_LONG,
    DUPLEX_SHORT,
    DUPLEX_SIMPLEX,
    PAGES_PER_SHEET_1,
    PAGES_PER_SHEET_LABELS,
    PAGES_PER_SHEET_ORDER,
    PAPER_DEFAULT,
    PAPER_SIZE_LABELS,
    PAPER_SIZE_ORDER,
    PresetConfig,
    PrinterInfo,
    SCALING_FIT,
    SCALING_LABELS,
    SCALING_NOSCALE,
    SCALING_SHRINK,
    TARGET_GROUP_BW,
    TARGET_GROUP_COLOR,
    TARGET_GROUP_LABELS,
    TARGET_GROUP_MANUAL,
    normalize_pages_per_sheet,
)


class SettingsDialog(QDialog):
    """Modal Arabic RTL dialog to configure branch settings, printers, and presets."""

    def __init__(
        self,
        config: AppConfig,
        available_printers: List[PrinterInfo],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setLayoutDirection(Qt.RightToLeft)
        self.setWindowTitle("إعدادات {0} — الفرع والطابعات والأزرار الجاهزة".format(APP_PRODUCT_NAME))
        self.setMinimumSize(860, 620)

        self._original_config = config
        self._config = copy.deepcopy(config)
        self._available_printers = list(available_printers)

        self._build_ui()
        self._load_into_widgets()

    def get_updated_config(self) -> AppConfig:
        """Return the updated AppConfig after dialog acceptance."""
        return self._config

    def _build_ui(self) -> None:
        root_layout = QVBoxLayout(self)
        root_layout.setSpacing(12)

        self.tabs = QTabWidget()
        self.tabs.setLayoutDirection(Qt.RightToLeft)

        self.tabs.addTab(self._build_general_tab(), "إعدادات الفرع والمسارات")
        self.tabs.addTab(self._build_printers_tab(), "طابعات الفرع (أبيض وأسود / ألوان)")
        self.tabs.addTab(self._build_presets_tab(), "الأزرار الجاهزة (Presets)")

        root_layout.addWidget(self.tabs)

        # Save / Cancel buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch(1)

        self.save_btn = QPushButton("حفظ الإعدادات")
        self.save_btn.setObjectName("PrimaryPrintBtn")
        self.save_btn.clicked.connect(self._on_save_clicked)

        self.cancel_btn = QPushButton("إلغاء")
        self.cancel_btn.clicked.connect(self.reject)

        btn_row.addWidget(self.save_btn)
        btn_row.addWidget(self.cancel_btn)
        root_layout.addLayout(btn_row)

    def _build_general_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(12)

        branch_group = QGroupBox("بيانات الفرع والأداء")
        form = QFormLayout(branch_group)
        form.setLabelAlignment(Qt.AlignRight)

        self.branch_name_edit = QLineEdit()
        self.branch_name_edit.setPlaceholderText("مثال: فرع الجامعة - المطبعة الرئيسية")
        form.addRow("اسم الفرع:", self.branch_name_edit)

        self.max_workers_spin = QSpinBox()
        self.max_workers_spin.setRange(1, 16)
        self.max_workers_spin.setToolTip("عدد الخيوط المتزامنة لإرسال الملفات لعدة طابعات معاً")
        form.addRow("عدد الطابعات المتزامنة (Threads):", self.max_workers_spin)

        self.timeout_spin = QSpinBox()
        self.timeout_spin.setRange(30, 3600)
        self.timeout_spin.setSuffix(" ثانية")
        form.addRow("مهلة إرسال الملف للطباعة:", self.timeout_spin)

        self.optimize_dpi_spin = QSpinBox()
        self.optimize_dpi_spin.setRange(150, 200)
        self.optimize_dpi_spin.setSingleStep(5)
        self.optimize_dpi_spin.setSuffix(" DPI")
        self.optimize_dpi_spin.setToolTip(
            "دقة تقليص الصور عند تفعيل خيار تبسيط الملفات التقيلة (150 إلى 200 DPI)"
        )
        form.addRow("دقة تبسيط الملفات التقيلة:", self.optimize_dpi_spin)

        self.auto_tray_bin_checkbox = QCheckBox(
            "اختيار درج الورق تلقائياً حسب المقاس (bin=auto في SumatraPDF)"
        )
        self.auto_tray_bin_checkbox.setToolTip(
            "يرسل bin=auto مع أوامر SumatraPDF لتختار الطابعة الدرج المطابق لمقاس الورق تلقائياً"
        )
        form.addRow("", self.auto_tray_bin_checkbox)

        self.auto_clean_checkbox = QCheckBox("حذف الملفات المؤقتة من مجلد temp/ تلقائياً بعد الطباعة")
        form.addRow("", self.auto_clean_checkbox)

        layout.addWidget(branch_group)

        paths_group = QGroupBox("مسارات الأدوات الخارجية (تعمل بدون إنترنت)")
        paths_form = QFormLayout(paths_group)
        paths_form.setLabelAlignment(Qt.AlignRight)

        # SumatraPDF path row
        sumatra_row = QHBoxLayout()
        self.sumatra_path_edit = QLineEdit()
        self.sumatra_path_edit.setPlaceholderText(r"bin\SumatraPDF.exe")
        browse_sumatra_btn = QPushButton("استعراض...")
        browse_sumatra_btn.clicked.connect(self._browse_sumatra)
        test_sumatra_btn = QPushButton("فحص المسار")
        test_sumatra_btn.clicked.connect(self._test_sumatra)
        sumatra_row.addWidget(self.sumatra_path_edit, 1)
        sumatra_row.addWidget(browse_sumatra_btn)
        sumatra_row.addWidget(test_sumatra_btn)
        paths_form.addRow("مسار SumatraPDF.exe:", sumatra_row)

        self.sumatra_status_label = QLabel("")
        paths_form.addRow("", self.sumatra_status_label)

        # LibreOffice soffice path row
        soffice_row = QHBoxLayout()
        self.soffice_path_edit = QLineEdit()
        self.soffice_path_edit.setPlaceholderText("اختياري (يُستخدم تلقائياً كبديل عند عدم توفر Word)")
        browse_soffice_btn = QPushButton("استعراض...")
        browse_soffice_btn.clicked.connect(self._browse_soffice)
        detect_soffice_btn = QPushButton("كشف تلقائي")
        detect_soffice_btn.clicked.connect(self._detect_soffice)
        soffice_row.addWidget(self.soffice_path_edit, 1)
        soffice_row.addWidget(browse_soffice_btn)
        soffice_row.addWidget(detect_soffice_btn)
        paths_form.addRow("مسار LibreOffice (soffice.exe):", soffice_row)

        # Temp cleanup button
        temp_row = QHBoxLayout()
        clean_temp_btn = QPushButton("تنظيف مجلد temp/ الآن")
        clean_temp_btn.clicked.connect(self._clean_temp_now)
        temp_row.addWidget(clean_temp_btn)
        temp_row.addStretch(1)
        paths_form.addRow("الملفات المؤقتة:", temp_row)

        layout.addWidget(paths_group)

        # Support & Renewal Badge (PrintFlow Pro — WhatsApp 01000640799)
        support_frame = QFrame()
        support_frame.setObjectName("SupportBadgeFrame")
        support_layout = QHBoxLayout(support_frame)
        support_layout.setContentsMargins(12, 8, 12, 8)
        about_lbl = QLabel("{0} v{1}".format(APP_PRODUCT_NAME, APP_VERSION))
        about_lbl.setStyleSheet("color: #0F172A; font-weight: bold;")
        support_lbl = QLabel(SUPPORT_WHATSAPP_BADGE)
        support_lbl.setObjectName("SupportBadgeLabel")
        support_layout.addWidget(about_lbl)
        support_layout.addStretch(1)
        support_layout.addWidget(support_lbl)
        layout.addWidget(support_frame)

        layout.addStretch(1)
        return tab

    def _build_printers_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        hint = QLabel(
            "حدد طابعات الأبيض والأسود وطابعات الألوان الخاصة بهذا الفرع. "
            "عند الضغط على أي زر جاهز (مثل مذكرة داخلي أو غلاف)، سيتم اختيار الطابعات المرتبطة به تلقائياً."
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)

        lists_row = QHBoxLayout()

        bw_group = QGroupBox("طابعات الأبيض والأسود الافتراضية (يمكن اختيار أكثر من طابعة للتوزيع)")
        bw_layout = QVBoxLayout(bw_group)
        self.bw_printers_list = QListWidget()
        bw_layout.addWidget(self.bw_printers_list)
        lists_row.addWidget(bw_group, 1)

        color_group = QGroupBox("طابعات الألوان الافتراضية (للأغلفة والملفات الملونة)")
        color_layout = QVBoxLayout(color_group)
        self.color_printers_list = QListWidget()
        color_layout.addWidget(self.color_printers_list)
        lists_row.addWidget(color_group, 1)

        layout.addLayout(lists_row, 1)
        return tab

    def _build_presets_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        toolbar = QHBoxLayout()
        add_btn = QPushButton("+ إضافة زر جاهز")
        add_btn.setObjectName("ActionBlueBtn")
        add_btn.clicked.connect(self._add_preset_row)

        remove_btn = QPushButton("حذف المحدد")
        remove_btn.clicked.connect(self._remove_selected_preset)

        reset_btn = QPushButton("استعادة الافتراضي")
        reset_btn.clicked.connect(self._reset_default_presets)

        toolbar.addWidget(add_btn)
        toolbar.addWidget(remove_btn)
        toolbar.addStretch(1)
        toolbar.addWidget(reset_btn)
        layout.addLayout(toolbar)

        self.presets_table = QTableWidget(0, 9)
        self.presets_table.setLayoutDirection(Qt.RightToLeft)
        self.presets_table.setHorizontalHeaderLabels(
            [
                "اسم الزر الجاهز",
                "الوجهين",
                "الألوان",
                "النسخ",
                "توجيه الطابعات",
                "المقياس",
                "مقاس الورق",
                "في الورقة",
                "اختصار",
            ]
        )
        header = self.presets_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        for col in range(1, 9):
            header.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        self.presets_table.verticalHeader().setDefaultSectionSize(38)
        layout.addWidget(self.presets_table, 1)

        return tab

    def _load_into_widgets(self) -> None:
        self.branch_name_edit.setText(self._config.branch_name)
        self.max_workers_spin.setValue(int(self._config.max_workers))
        self.timeout_spin.setValue(int(self._config.print_timeout_seconds))
        self.optimize_dpi_spin.setValue(int(self._config.optimize_dpi))
        self.auto_tray_bin_checkbox.setChecked(bool(self._config.auto_tray_bin))
        self.auto_clean_checkbox.setChecked(bool(self._config.auto_clean_temp))
        self.sumatra_path_edit.setText(self._config.sumatra_path)
        self.soffice_path_edit.setText(self._config.soffice_path)
        self._update_sumatra_status_label()

        # Populate printer checklists (include saved printers even if currently missing)
        known_names = [p.name for p in self._available_printers]
        printer_map = {p.name: p for p in self._available_printers}

        all_names = list(known_names)
        for saved in self._config.default_bw_printers + self._config.default_color_printers:
            if saved not in all_names:
                all_names.append(saved)

        self._populate_printer_checklist(
            self.bw_printers_list,
            all_names,
            printer_map,
            set(self._config.default_bw_printers),
        )
        self._populate_printer_checklist(
            self.color_printers_list,
            all_names,
            printer_map,
            set(self._config.default_color_printers),
        )

        # Populate presets table
        self.presets_table.setRowCount(0)
        for preset in self._config.presets:
            self._append_preset_row(preset)

    def _populate_printer_checklist(
        self,
        list_widget: QListWidget,
        printer_names: List[str],
        printer_map: dict,
        checked_set: set,
    ) -> None:
        list_widget.clear()
        if not printer_names:
            placeholder = QListWidgetItem("لا توجد طابعات مكتشفة حالياً على الجهاز")
            placeholder.setFlags(Qt.NoItemFlags)
            list_widget.addItem(placeholder)
            return

        for name in printer_names:
            pinfo = printer_map.get(name)
            if pinfo is None:
                label = "{0}  [غير موجودة حالياً]".format(name)
            else:
                label = "{0}  [{1}]".format(name, pinfo.status_text)

            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, name)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            item.setCheckState(Qt.Checked if name in checked_set else Qt.Unchecked)

            if pinfo is None or not pinfo.is_healthy:
                item.setForeground(QColor("#B91C1C"))
            list_widget.addItem(item)

    def _append_preset_row(self, preset: PresetConfig) -> None:
        row = self.presets_table.rowCount()
        self.presets_table.insertRow(row)

        name_item = QTableWidgetItem(preset.name)
        name_item.setData(Qt.UserRole, preset.id)
        self.presets_table.setItem(row, 0, name_item)

        duplex_combo = QComboBox()
        for key in (DUPLEX_SIMPLEX, DUPLEX_LONG, DUPLEX_SHORT):
            duplex_combo.addItem(DUPLEX_LABELS[key], key)
        idx = duplex_combo.findData(preset.duplex)
        if idx >= 0:
            duplex_combo.setCurrentIndex(idx)
        self.presets_table.setCellWidget(row, 1, duplex_combo)

        color_combo = QComboBox()
        for key in (COLOR_BW, COLOR_COLOR):
            color_combo.addItem(COLOR_LABELS[key], key)
        idx = color_combo.findData(preset.color)
        if idx >= 0:
            color_combo.setCurrentIndex(idx)
        self.presets_table.setCellWidget(row, 2, color_combo)

        copies_spin = QSpinBox()
        copies_spin.setRange(1, 9999)
        copies_spin.setValue(max(1, int(preset.copies)))
        self.presets_table.setCellWidget(row, 3, copies_spin)

        group_combo = QComboBox()
        for key in (TARGET_GROUP_BW, TARGET_GROUP_COLOR, TARGET_GROUP_MANUAL):
            group_combo.addItem(TARGET_GROUP_LABELS[key], key)
        idx = group_combo.findData(preset.target_group)
        if idx >= 0:
            group_combo.setCurrentIndex(idx)
        self.presets_table.setCellWidget(row, 4, group_combo)

        scaling_combo = QComboBox()
        for key in (SCALING_FIT, SCALING_NOSCALE, SCALING_SHRINK):
            scaling_combo.addItem(SCALING_LABELS[key], key)
        idx = scaling_combo.findData(preset.scaling)
        if idx >= 0:
            scaling_combo.setCurrentIndex(idx)
        self.presets_table.setCellWidget(row, 5, scaling_combo)

        paper_combo = QComboBox()
        for key in PAPER_SIZE_ORDER:
            paper_combo.addItem(PAPER_SIZE_LABELS[key], key)
        idx = paper_combo.findData(preset.paper_size)
        if idx >= 0:
            paper_combo.setCurrentIndex(idx)
        self.presets_table.setCellWidget(row, 6, paper_combo)

        nup_combo = QComboBox()
        for key in PAGES_PER_SHEET_ORDER:
            nup_combo.addItem(PAGES_PER_SHEET_LABELS[key], key)
        idx = nup_combo.findData(normalize_pages_per_sheet(preset.pages_per_sheet))
        if idx >= 0:
            nup_combo.setCurrentIndex(idx)
        self.presets_table.setCellWidget(row, 7, nup_combo)

        shortcut_item = QTableWidgetItem(preset.shortcut)
        shortcut_item.setTextAlignment(Qt.AlignCenter)
        self.presets_table.setItem(row, 8, shortcut_item)

    def _add_preset_row(self) -> None:
        new_preset = PresetConfig(
            id="preset_" + uuid.uuid4().hex[:8],
            name="إعداد جديد",
            duplex=DUPLEX_LONG,
            color=COLOR_BW,
            copies=1,
            target_group=TARGET_GROUP_BW,
            scaling=SCALING_FIT,
            shortcut="",
        )
        self._append_preset_row(new_preset)
        self.presets_table.selectRow(self.presets_table.rowCount() - 1)

    def _remove_selected_preset(self) -> None:
        row = self.presets_table.currentRow()
        if row < 0:
            return
        if self.presets_table.rowCount() <= 1:
            QMessageBox.warning(self, "تنبيه", "يجب الإبقاء على زر جاهز واحد على الأقل.")
            return
        self.presets_table.removeRow(row)

    def _reset_default_presets(self) -> None:
        reply = QMessageBox.question(
            self,
            "استعادة الإعدادات الافتراضية",
            "هل تريد استعادة الأزرار الجاهزة الثلاثة الافتراضية؟",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        self.presets_table.setRowCount(0)
        for preset in get_default_presets():
            self._append_preset_row(preset)

    def _browse_sumatra(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "اختر ملف SumatraPDF.exe",
            get_app_dir(),
            "ملفات تنفيذية (*.exe);;كل الملفات (*.*)",
        )
        if path:
            self.sumatra_path_edit.setText(os.path.normpath(path))
            self._update_sumatra_status_label()

    def _test_sumatra(self) -> None:
        self._update_sumatra_status_label()
        resolved = self._resolve_entered_sumatra()
        if os.path.isfile(resolved):
            QMessageBox.information(
                self,
                "فحص SumatraPDF",
                "تم العثور على SumatraPDF.exe بنجاح:\n{0}".format(resolved),
            )
        else:
            QMessageBox.warning(
                self,
                "SumatraPDF غير موجود",
                "لم يتم العثور على الملف في المسار:\n{0}\n\n"
                "يرجى تحميل النسخة المحمولة 32-bit من SumatraPDF ووضعها داخل مجلد bin/.".format(
                    resolved
                ),
            )

    def _resolve_entered_sumatra(self) -> str:
        raw = self.sumatra_path_edit.text().strip() or os.path.join("bin", "SumatraPDF.exe")
        if os.path.isabs(raw):
            return os.path.normpath(raw)
        return os.path.normpath(os.path.join(get_app_dir(), raw))

    def _update_sumatra_status_label(self) -> None:
        resolved = self._resolve_entered_sumatra()
        if os.path.isfile(resolved):
            self.sumatra_status_label.setText("الحالة: موجود وجاهز ({0})".format(resolved))
            self.sumatra_status_label.setStyleSheet("color: #047857; font-weight: bold;")
        else:
            self.sumatra_status_label.setText(
                "الحالة: غير موجود في ({0}) - يرجى وضعه في مجلد bin/".format(resolved)
            )
            self.sumatra_status_label.setStyleSheet("color: #B91C1C; font-weight: bold;")

    def _browse_soffice(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "اختر ملف soffice.exe (LibreOffice)",
            r"C:\Program Files",
            "ملفات تنفيذية (*.exe);;كل الملفات (*.*)",
        )
        if path:
            self.soffice_path_edit.setText(os.path.normpath(path))

    def _detect_soffice(self) -> None:
        found = find_soffice_executable(self.soffice_path_edit.text().strip())
        if found:
            self.soffice_path_edit.setText(found)
            QMessageBox.information(
                self,
                "تم العثور على LibreOffice",
                "تم اكتشاف soffice بنجاح:\n{0}".format(found),
            )
        else:
            QMessageBox.warning(
                self,
                "غير مثبت",
                "لم يتم العثور على LibreOffice على هذا الجهاز. "
                "سيتم استخدام Microsoft Word تلقائياً لتحويل ملفات DOCX.",
            )

    def _clean_temp_now(self) -> None:
        temp_dir = self._config.resolve_temp_dir()
        removed = cleanup_temp_dir(temp_dir)
        QMessageBox.information(
            self,
            "تنظيف الملفات المؤقتة",
            "تم حذف {0} عنصر من مجلد الملفات المؤقتة.".format(removed),
        )

    def _collect_checked_printers(self, list_widget: QListWidget) -> List[str]:
        checked: List[str] = []
        for idx in range(list_widget.count()):
            item = list_widget.item(idx)
            name = item.data(Qt.UserRole)
            if name and item.checkState() == Qt.Checked:
                checked.append(str(name))
        return checked

    def _collect_presets(self) -> List[PresetConfig]:
        presets: List[PresetConfig] = []
        for row in range(self.presets_table.rowCount()):
            name_item = self.presets_table.item(row, 0)
            name = (name_item.text() if name_item else "").strip()
            if not name:
                continue
            preset_id = (
                str(name_item.data(Qt.UserRole))
                if name_item and name_item.data(Qt.UserRole)
                else "preset_" + uuid.uuid4().hex[:8]
            )
            duplex_combo = self.presets_table.cellWidget(row, 1)
            color_combo = self.presets_table.cellWidget(row, 2)
            copies_spin = self.presets_table.cellWidget(row, 3)
            group_combo = self.presets_table.cellWidget(row, 4)
            scaling_combo = self.presets_table.cellWidget(row, 5)
            paper_combo = self.presets_table.cellWidget(row, 6)
            nup_combo = self.presets_table.cellWidget(row, 7)
            shortcut_item = self.presets_table.item(row, 8)

            presets.append(
                PresetConfig(
                    id=preset_id,
                    name=name,
                    duplex=str(duplex_combo.currentData()) if isinstance(duplex_combo, QComboBox) else DUPLEX_LONG,
                    color=str(color_combo.currentData()) if isinstance(color_combo, QComboBox) else COLOR_BW,
                    copies=int(copies_spin.value()) if isinstance(copies_spin, QSpinBox) else 1,
                    target_group=str(group_combo.currentData()) if isinstance(group_combo, QComboBox) else TARGET_GROUP_BW,
                    scaling=str(scaling_combo.currentData()) if isinstance(scaling_combo, QComboBox) else SCALING_FIT,
                    shortcut=(shortcut_item.text().strip() if shortcut_item else ""),
                    paper_size=(
                        str(paper_combo.currentData() or PAPER_DEFAULT)
                        if isinstance(paper_combo, QComboBox)
                        else PAPER_DEFAULT
                    ),
                    pages_per_sheet=(
                        normalize_pages_per_sheet(nup_combo.currentData())
                        if isinstance(nup_combo, QComboBox)
                        else PAGES_PER_SHEET_1
                    ),
                )
            )
        return presets

    def _on_save_clicked(self) -> None:
        presets = self._collect_presets()
        if not presets:
            QMessageBox.warning(self, "تنبيه", "يجب وجود زر جاهز واحد على الأقل باسم صحيح.")
            return

        self._config.branch_name = self.branch_name_edit.text().strip() or "الفرع الرئيسي"
        self._config.max_workers = int(self.max_workers_spin.value())
        self._config.print_timeout_seconds = int(self.timeout_spin.value())
        self._config.optimize_dpi = int(self.optimize_dpi_spin.value())
        self._config.auto_tray_bin = bool(self.auto_tray_bin_checkbox.isChecked())
        self._config.auto_clean_temp = bool(self.auto_clean_checkbox.isChecked())
        self._config.sumatra_path = (
            self.sumatra_path_edit.text().strip() or os.path.join("bin", "SumatraPDF.exe")
        )
        self._config.soffice_path = self.soffice_path_edit.text().strip()
        self._config.default_bw_printers = self._collect_checked_printers(self.bw_printers_list)
        self._config.default_color_printers = self._collect_checked_printers(self.color_printers_list)
        self._config.presets = presets

        self.accept()
