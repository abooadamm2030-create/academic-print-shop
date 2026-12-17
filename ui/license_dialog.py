# -*- coding: utf-8 -*-
"""Arabic RTL License & Activation Dialog for PrintFlow Pro (PyQt5, Win7/10/11)."""
from __future__ import annotations

from typing import Optional

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QApplication,
    QDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.licensing import (
    APP_PRODUCT_NAME,
    LICENSE_ACTIVE,
    LICENSE_CLOCK_TAMPERED,
    LICENSE_EXPIRED,
    LICENSE_INVALID,
    LICENSE_TRIAL,
    LicenseManager,
    LicenseStatus,
    SUPPORT_WHATSAPP_BADGE,
    SUPPORT_WHATSAPP_NUMBER,
)


class LicenseDialog(QDialog):
    """Modal Arabic RTL dialog for offline activation, 7-day trial, and renewal info."""

    def __init__(
        self,
        license_manager: LicenseManager,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setLayoutDirection(Qt.RightToLeft)
        self.setWindowTitle("الترخيص والتفعيل — {0}".format(APP_PRODUCT_NAME))
        self.setMinimumSize(640, 560)

        self._license_manager = license_manager
        self._status: LicenseStatus = self._license_manager.check_license()

        self._build_ui()
        self._refresh_ui()

    def get_license_status(self) -> LicenseStatus:
        """Return the latest evaluated LicenseStatus."""
        return self._status

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(12)
        root.setContentsMargins(16, 14, 16, 14)

        # Header Banner
        header = QFrame()
        header.setObjectName("HeaderBar")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(14, 10, 14, 10)

        title_lbl = QLabel("{0} — إدارة الترخيص والتفعيل".format(APP_PRODUCT_NAME))
        title_lbl.setObjectName("HeaderTitle")
        header_layout.addWidget(title_lbl)
        header_layout.addStretch(1)
        root.addWidget(header)

        # 1. Current License Status Group
        status_group = QGroupBox("حالة الترخيص الحالية")
        status_form = QFormLayout(status_group)
        status_form.setLabelAlignment(Qt.AlignRight)
        status_form.setSpacing(8)

        self.status_badge_label = QLabel("")
        self.status_badge_label.setAlignment(Qt.AlignCenter)
        self.status_badge_label.setMinimumHeight(30)
        status_form.addRow("الحالة:", self.status_badge_label)

        self.customer_label = QLabel("-")
        status_form.addRow("اسم العميل / المكتبة:", self.customer_label)

        self.plan_label = QLabel("-")
        status_form.addRow("نوع الاشتراك:", self.plan_label)

        self.expiry_label = QLabel("-")
        status_form.addRow("تاريخ الانتهاء:", self.expiry_label)

        self.detail_message_label = QLabel("")
        self.detail_message_label.setWordWrap(True)
        self.detail_message_label.setStyleSheet("color: #334155; font-weight: normal;")
        status_form.addRow("التفاصيل:", self.detail_message_label)

        root.addWidget(status_group)

        # 2. Machine ID (HWID) Group
        hwid_group = QGroupBox("كود الجهاز (Machine ID) — مطلوب لإصدار التفعيل")
        hwid_layout = QVBoxLayout(hwid_group)
        hwid_layout.setSpacing(8)

        hwid_row = QHBoxLayout()
        hwid_row.setSpacing(10)

        self.hwid_edit = QLineEdit(self._license_manager.hwid)
        self.hwid_edit.setReadOnly(True)
        self.hwid_edit.setAlignment(Qt.AlignCenter)
        self.hwid_edit.setStyleSheet(
            "font-family: 'Consolas', 'Courier New', monospace;"
            "font-size: 13pt; font-weight: bold; color: #0F172A;"
            "background-color: #F8FAFC; border: 2px solid #2563EB; padding: 6px;"
        )

        self.copy_hwid_btn = QPushButton("نسخ كود الجهاز")
        self.copy_hwid_btn.setObjectName("ActionBlueBtn")
        self.copy_hwid_btn.setMinimumHeight(36)
        self.copy_hwid_btn.setMinimumWidth(155)
        self.copy_hwid_btn.clicked.connect(self._on_copy_hwid)

        hwid_row.addWidget(self.hwid_edit, 1)
        hwid_row.addWidget(self.copy_hwid_btn)
        hwid_layout.addLayout(hwid_row)

        # Renewal & Support Box (Egyptian / simple Arabic + WhatsApp 01000640799)
        support_frame = QFrame()
        support_frame.setObjectName("SupportBadgeFrame")
        support_layout = QVBoxLayout(support_frame)
        support_layout.setContentsMargins(12, 8, 12, 8)
        support_layout.setSpacing(4)

        instructions_lbl = QLabel(
            "لتفعيل البرنامج أو تجديد الاشتراك: اضغط «نسخ كود الجهاز» وابعته على الواتساب، "
            "وهيوصلك كود التفعيل فوراً (التفعيل يعمل بدون إنترنت)."
        )
        instructions_lbl.setWordWrap(True)
        instructions_lbl.setStyleSheet("color: #1E293B; font-weight: normal;")

        whatsapp_row = QHBoxLayout()
        whatsapp_lbl = QLabel(SUPPORT_WHATSAPP_BADGE)
        whatsapp_lbl.setObjectName("SupportBadgeLabel")

        self.copy_whatsapp_btn = QPushButton("نسخ الرقم")
        self.copy_whatsapp_btn.clicked.connect(self._on_copy_whatsapp)

        whatsapp_row.addWidget(whatsapp_lbl, 1)
        whatsapp_row.addWidget(self.copy_whatsapp_btn)

        support_layout.addWidget(instructions_lbl)
        support_layout.addLayout(whatsapp_row)
        hwid_layout.addWidget(support_frame)

        root.addWidget(hwid_group)

        # 3. Activation Key Input Group
        activate_group = QGroupBox("إدخال كود التفعيل")
        activate_layout = QVBoxLayout(activate_group)
        activate_layout.setSpacing(8)

        self.key_input = QPlainTextEdit()
        self.key_input.setPlaceholderText("الصق كود التفعيل هنا (يبدأ بـ PFP1-)...")
        self.key_input.setMaximumHeight(82)
        self.key_input.setStyleSheet(
            "font-family: 'Consolas', 'Courier New', monospace; font-size: 9.5pt;"
        )
        activate_layout.addWidget(self.key_input)

        action_row = QHBoxLayout()
        action_row.setSpacing(10)

        self.activate_btn = QPushButton("تفعيل البرنامج")
        self.activate_btn.setObjectName("PrimaryPrintBtn")
        self.activate_btn.clicked.connect(self._on_activate_clicked)

        self.trial_btn = QPushButton("بدء التجربة المجانية (7 أيام)")
        self.trial_btn.setObjectName("ActionBlueBtn")
        self.trial_btn.setMinimumHeight(40)
        self.trial_btn.clicked.connect(self._on_start_trial_clicked)

        self.close_btn = QPushButton("إغلاق")
        self.close_btn.setMinimumHeight(40)
        self.close_btn.clicked.connect(self.accept)

        action_row.addWidget(self.activate_btn)
        action_row.addWidget(self.trial_btn)
        action_row.addStretch(1)
        action_row.addWidget(self.close_btn)
        activate_layout.addLayout(action_row)

        root.addWidget(activate_group)

    def _refresh_ui(self) -> None:
        st = self._status
        self.hwid_edit.setText(st.hwid)

        if st.status == LICENSE_ACTIVE:
            badge_bg, badge_fg, badge_border = "#DCFCE7", "#166534", "#22C55E"
            badge_text = "مفعّل — متبقي {0} يوم".format(st.days_remaining)
        elif st.status == LICENSE_TRIAL:
            badge_bg, badge_fg, badge_border = "#FEF3C7", "#92400E", "#F59E0B"
            badge_text = "تجربة مجانية — متبقي {0} يوم".format(st.days_remaining)
        elif st.status == LICENSE_CLOCK_TAMPERED:
            badge_bg, badge_fg, badge_border = "#FEE2E2", "#991B1B", "#EF4444"
            badge_text = "تلاعب في تاريخ الجهاز — يرجى ضبط الساعة أو التجديد"
        elif st.status == LICENSE_EXPIRED:
            badge_bg, badge_fg, badge_border = "#FEE2E2", "#991B1B", "#EF4444"
            badge_text = "منتهي — يرجى تجديد الاشتراك"
        elif st.status == LICENSE_INVALID:
            badge_bg, badge_fg, badge_border = "#FEE2E2", "#991B1B", "#EF4444"
            badge_text = "غير صالح"
        else:
            badge_bg, badge_fg, badge_border = "#E2E8F0", "#334155", "#94A3B8"
            badge_text = "غير مفعّل"

        self.status_badge_label.setText(badge_text)
        self.status_badge_label.setStyleSheet(
            "background-color: {0}; color: {1}; border: 1px solid {2};"
            "border-radius: 6px; padding: 4px 12px; font-weight: bold; font-size: 10.5pt;".format(
                badge_bg, badge_fg, badge_border
            )
        )

        self.customer_label.setText(st.customer_name or "-")
        self.plan_label.setText(st.plan_label_ar if (st.is_valid or st.plan) else "-")
        if st.expiry_date:
            self.expiry_label.setText(
                "{0} (متبقي {1} يوم)".format(st.expiry_date, st.days_remaining)
                if st.is_valid
                else "{0} (منتهي)".format(st.expiry_date)
            )
        else:
            self.expiry_label.setText("-")

        self.detail_message_label.setText(st.message)

        # Show Free Trial button ONLY when trial has not been used yet
        self.trial_btn.setVisible(bool(st.can_start_trial))
        self.trial_btn.setEnabled(bool(st.can_start_trial))

    def _on_copy_hwid(self) -> None:
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self._license_manager.hwid)
        self.copy_hwid_btn.setText("تم النسخ ✔")
        QMessageBox.information(
            self,
            "تم نسخ كود الجهاز",
            "تم نسخ كود الجهاز:\n{0}\n\nابعته على واتساب ({1}) للحصول على كود التفعيل.".format(
                self._license_manager.hwid, SUPPORT_WHATSAPP_NUMBER
            ),
        )
        self.copy_hwid_btn.setText("نسخ كود الجهاز")

    def _on_copy_whatsapp(self) -> None:
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(SUPPORT_WHATSAPP_NUMBER)
        QMessageBox.information(
            self,
            "تم النسخ",
            "تم نسخ رقم الواتساب: {0}".format(SUPPORT_WHATSAPP_NUMBER),
        )

    def _on_activate_clicked(self) -> None:
        raw_key = self.key_input.toPlainText().strip()
        if not raw_key:
            QMessageBox.warning(
                self,
                "كود التفعيل فارغ",
                "يرجى لصق كود التفعيل أولاً ثم الضغط على «تفعيل البرنامج».",
            )
            self.key_input.setFocus()
            return

        ok, status, msg = self._license_manager.activate_license(raw_key)
        self._status = status
        self._refresh_ui()
        if ok:
            self.key_input.clear()
            QMessageBox.information(self, "تم التفعيل بنجاح", msg)
            self.accept()
        else:
            QMessageBox.warning(self, "فشل التفعيل", msg)

    def _on_start_trial_clicked(self) -> None:
        ok, status, msg = self._license_manager.start_free_trial()
        self._status = status
        self._refresh_ui()
        if ok:
            QMessageBox.information(self, "تم تفعيل التجربة المجانية", msg)
            self.accept()
        else:
            QMessageBox.warning(self, "تعذر بدء التجربة المجانية", msg)
