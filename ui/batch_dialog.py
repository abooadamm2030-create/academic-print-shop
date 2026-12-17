# -*- coding: utf-8 -*-
"""Saved Batches Dialog (باقات المذكرات الجاهزة) - Arabic RTL PyQt5."""
from __future__ import annotations

import os
from typing import List, Optional, Tuple

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QBrush, QColor
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.batches import BatchManager, SavedBatch
from core.models import (
    COLOR_LABELS,
    DUPLEX_LABELS,
    PAGES_PER_SHEET_LABELS,
    PAPER_SIZE_LABELS,
)


class LoadBatchDialog(QDialog):
    """Modal Arabic RTL dialog to inspect, load, or delete saved study-guide batches."""

    def __init__(
        self,
        batch_manager: BatchManager,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setLayoutDirection(Qt.RightToLeft)
        self.setWindowTitle("فتح باقة مذكرات جاهزة")
        self.setMinimumSize(900, 560)

        self._batch_manager = batch_manager
        self._batches: List[SavedBatch] = []
        self._selected_batch: Optional[SavedBatch] = None

        self._build_ui()
        self._reload_batches()

    def get_result(self) -> Tuple[Optional[SavedBatch], Optional[int], bool]:
        """Return (selected_batch, unified_copies_override_or_None, replace_queue)."""
        unified = (
            int(self.unified_copies_spin.value())
            if self.unified_copies_checkbox.isChecked()
            else None
        )
        replace = bool(self.replace_queue_checkbox.isChecked())
        return self._selected_batch, unified, replace

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(10)

        splitter = QSplitter(Qt.Horizontal)
        splitter.setLayoutDirection(Qt.RightToLeft)

        # Right pane: Saved batches list
        left_group = QGroupBox("الباقات المحفوظة (batches.json)")
        left_layout = QVBoxLayout(left_group)
        self.batches_list = QListWidget()
        self.batches_list.setLayoutDirection(Qt.RightToLeft)
        self.batches_list.currentRowChanged.connect(self._on_batch_selected)
        self.batches_list.itemDoubleClicked.connect(lambda _it: self._on_load_clicked())
        left_layout.addWidget(self.batches_list, 1)

        self.delete_btn = QPushButton("حذف الباقة المحددة")
        self.delete_btn.setObjectName("DangerBtn")
        self.delete_btn.clicked.connect(self._on_delete_clicked)
        left_layout.addWidget(self.delete_btn)
        splitter.addWidget(left_group)

        # Left pane: Selected batch contents preview
        right_group = QGroupBox("ملفات الباقة المحددة")
        right_layout = QVBoxLayout(right_group)

        self.batch_info_label = QLabel("اختر باقة من القائمة لعرض ملفاتها.")
        self.batch_info_label.setWordWrap(True)
        right_layout.addWidget(self.batch_info_label)

        self.preview_table = QTableWidget(0, 9)
        self.preview_table.setLayoutDirection(Qt.RightToLeft)
        self.preview_table.setHorizontalHeaderLabels(
            [
                "اسم الملف",
                "النسخ",
                "نطاق الصفحات",
                "مقاس الورق",
                "في الورقة",
                "الوجهين",
                "الألوان",
                "فصل الغلاف",
                "حالة الملف",
            ]
        )
        self.preview_table.setAlternatingRowColors(True)
        self.preview_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.preview_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.preview_table.verticalHeader().setVisible(False)

        header = self.preview_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        for col in range(1, 9):
            header.setSectionResizeMode(col, QHeaderView.ResizeToContents)

        right_layout.addWidget(self.preview_table, 1)
        splitter.addWidget(right_group)

        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([290, 580])
        root.addWidget(splitter, 1)

        # Unified copies override & load mode
        options_group = QGroupBox("خيارات تحميل الباقة")
        opt_layout = QHBoxLayout(options_group)
        opt_layout.setSpacing(12)

        self.unified_copies_checkbox = QCheckBox("تطبيق عدد نسخ موحد على كل ملفات الباقة:")
        self.unified_copies_checkbox.toggled.connect(self._on_unified_toggled)

        self.unified_copies_spin = QSpinBox()
        self.unified_copies_spin.setRange(1, 9999)
        self.unified_copies_spin.setValue(10)
        self.unified_copies_spin.setEnabled(False)
        self.unified_copies_spin.setMinimumWidth(90)

        self.replace_queue_checkbox = QCheckBox("استبدال القائمة الحالية")
        self.replace_queue_checkbox.setChecked(True)

        opt_layout.addWidget(self.unified_copies_checkbox)
        opt_layout.addWidget(self.unified_copies_spin)
        opt_layout.addStretch(1)
        opt_layout.addWidget(self.replace_queue_checkbox)
        root.addWidget(options_group)

        # Action buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch(1)

        self.load_btn = QPushButton("فتح الباقة وتحميلها")
        self.load_btn.setObjectName("PrimaryPrintBtn")
        self.load_btn.clicked.connect(self._on_load_clicked)

        cancel_btn = QPushButton("إلغاء")
        cancel_btn.clicked.connect(self.reject)

        btn_row.addWidget(self.load_btn)
        btn_row.addWidget(cancel_btn)
        root.addLayout(btn_row)

    def _on_unified_toggled(self, checked: bool) -> None:
        self.unified_copies_spin.setEnabled(checked)

    def _reload_batches(self) -> None:
        self._batches = self._batch_manager.load_all()
        self.batches_list.clear()
        self.preview_table.setRowCount(0)
        self._selected_batch = None

        if not self._batches:
            placeholder = QListWidgetItem("لا توجد باقات محفوظة بعد")
            placeholder.setFlags(Qt.NoItemFlags)
            self.batches_list.addItem(placeholder)
            self.load_btn.setEnabled(False)
            self.delete_btn.setEnabled(False)
            self.batch_info_label.setText(
                "أضف ملفات في الشاشة الرئيسية ثم اضغط (حفظ القائمة كباقة) لإنشاء أول باقة."
            )
            return

        self.load_btn.setEnabled(True)
        self.delete_btn.setEnabled(True)

        for batch in self._batches:
            valid, missing = BatchManager.validate_batch_files(batch)
            warn = "  [⚠ {0} مفقود]".format(len(missing)) if missing else ""
            label = "{0}\n   {1} ملف | آخر تحديث: {2}{3}".format(
                batch.name, len(batch.items), batch.updated_at, warn
            )
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, batch.id)
            if missing:
                item.setForeground(QBrush(QColor("#B45309")))
            self.batches_list.addItem(item)

        self.batches_list.setCurrentRow(0)

    def _on_batch_selected(self, row: int) -> None:
        self.preview_table.setRowCount(0)
        if row < 0 or row >= len(self._batches):
            self._selected_batch = None
            return

        batch = self._batches[row]
        self._selected_batch = batch
        valid, missing = BatchManager.validate_batch_files(batch)

        if missing:
            self.batch_info_label.setText(
                "الباقة: {0}  |  إجمالي الملفات: {1}  |  "
                "تنبيه: {2} ملف مفقود أو تم نقله من مكانه!".format(
                    batch.name, len(batch.items), len(missing)
                )
            )
            self.batch_info_label.setStyleSheet("color: #B91C1C; font-weight: bold;")
        else:
            self.batch_info_label.setText(
                "الباقة: {0}  |  إجمالي الملفات: {1}  |  جميع الملفات موجودة وجاهزة.".format(
                    batch.name, len(batch.items)
                )
            )
            self.batch_info_label.setStyleSheet("color: #047857; font-weight: bold;")

        for item in batch.items:
            r = self.preview_table.rowCount()
            self.preview_table.insertRow(r)

            exists = os.path.isfile(item.file_path)
            name_cell = QTableWidgetItem(os.path.basename(item.file_path) or item.file_path)
            name_cell.setToolTip(item.file_path)
            self.preview_table.setItem(r, 0, name_cell)

            copies_cell = QTableWidgetItem(str(item.copies))
            copies_cell.setTextAlignment(Qt.AlignCenter)
            self.preview_table.setItem(r, 1, copies_cell)

            range_cell = QTableWidgetItem(item.page_range if item.page_range else "الكل")
            range_cell.setTextAlignment(Qt.AlignCenter)
            self.preview_table.setItem(r, 2, range_cell)

            paper_cell = QTableWidgetItem(PAPER_SIZE_LABELS.get(item.paper_size, "تلقائي"))
            paper_cell.setTextAlignment(Qt.AlignCenter)
            self.preview_table.setItem(r, 3, paper_cell)

            nup_cell = QTableWidgetItem(
                PAGES_PER_SHEET_LABELS.get(item.pages_per_sheet, "1 صفحة")
            )
            nup_cell.setTextAlignment(Qt.AlignCenter)
            self.preview_table.setItem(r, 4, nup_cell)

            duplex_cell = QTableWidgetItem(DUPLEX_LABELS.get(item.duplex, item.duplex))
            duplex_cell.setTextAlignment(Qt.AlignCenter)
            self.preview_table.setItem(r, 5, duplex_cell)

            color_cell = QTableWidgetItem(COLOR_LABELS.get(item.color, item.color))
            color_cell.setTextAlignment(Qt.AlignCenter)
            self.preview_table.setItem(r, 6, color_cell)

            split_cell = QTableWidgetItem("نعم" if item.split_color_cover else "لا")
            split_cell.setTextAlignment(Qt.AlignCenter)
            self.preview_table.setItem(r, 7, split_cell)

            status_cell = QTableWidgetItem("موجود" if exists else "✖ مفقود / تم نقله")
            status_cell.setTextAlignment(Qt.AlignCenter)
            if exists:
                status_cell.setBackground(QBrush(QColor("#DCFCE7")))
                status_cell.setForeground(QBrush(QColor("#166534")))
            else:
                status_cell.setBackground(QBrush(QColor("#FEE2E2")))
                status_cell.setForeground(QBrush(QColor("#991B1B")))
            self.preview_table.setItem(r, 8, status_cell)

    def _on_delete_clicked(self) -> None:
        if self._selected_batch is None:
            return
        reply = QMessageBox.question(
            self,
            "حذف الباقة",
            "هل تريد حذف الباقة ({0}) نهائياً؟".format(self._selected_batch.name),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        self._batch_manager.delete_batch(self._selected_batch.id)
        self._reload_batches()

    def _on_load_clicked(self) -> None:
        if self._selected_batch is None:
            QMessageBox.warning(self, "تنبيه", "يرجى اختيار باقة أولاً.")
            return
        self.accept()
