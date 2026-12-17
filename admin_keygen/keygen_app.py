# -*- coding: utf-8 -*-
"""Private Owner-Only Arabic RTL License Keygen GUI for PrintFlow Pro.

WARNING — OWNER ONLY:
- Keep `admin_keygen/` strictly on the owner's machine.
- NEVER ship `admin_keygen/`, `private_key.pem`, or `customers_log.csv` to customers.

Features:
- Inputs: Customer Name, Phone, Machine ID (`PF-XXXX-XXXX-XXXX`), Plan Duration
  (`7 أيام تجربة` / `6 شهور (180 يوم)` / `سنة (365 يوم)` / custom date).
- Generates ECDSA P-256 signed offline activation keys (`PFP1-...`).
- One-click "نسخ الكود" and "نسخ رسالة واتساب للعميل" (ready-to-send Arabic WhatsApp text).
- Maintains local `admin_keygen/customers_log.csv` (UTF-8-SIG for Excel) with built-in table view.

Compatible with Python 3.8.10 on Windows 7 SP1, Windows 10, and Windows 11.
"""
from __future__ import annotations

import csv
from datetime import date, datetime
import os
import sys
from typing import List, Optional

_ADMIN_DIR = os.path.dirname(os.path.abspath(__file__))
_PROJECT_ROOT = os.path.dirname(_ADMIN_DIR)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)
if _ADMIN_DIR not in sys.path:
    sys.path.insert(0, _ADMIN_DIR)

from PyQt5.QtCore import QDate, Qt
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDateEdit,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.licensing import (
    APP_PRODUCT_NAME,
    PLAN_12M,
    PLAN_6M,
    PLAN_CUSTOM,
    PLAN_LABELS,
    PLAN_TRIAL,
    SUPPORT_WHATSAPP_NUMBER,
    is_valid_hwid_format,
    normalize_hwid,
)
from generate_keys import (
    DEFAULT_PRIVATE_KEY_PATH,
    compute_expiry_for_plan,
    create_signed_license_key,
    generate_ecdsa_p256_keypair,
    update_embedded_public_key,
)
from ui.theme import APP_STYLESHEET, get_arabic_app_font


CUSTOMERS_LOG_CSV = os.path.join(_ADMIN_DIR, "customers_log.csv")
CSV_HEADERS = ["name", "phone", "hwid", "plan", "expiry", "issue_date"]
CSV_HEADERS_AR = [
    "اسم العميل / المكتبة",
    "رقم الهاتف / واتساب",
    "كود الجهاز (HWID)",
    "الباقة",
    "تاريخ الانتهاء",
    "تاريخ الإصدار",
]


def format_whatsapp_customer_message(
    customer_name: str,
    hwid: str,
    plan_label: str,
    expiry_date: str,
    license_key: str,
) -> str:
    """Build a clean ready-to-send Arabic WhatsApp message containing the activation key."""
    greeting_name = customer_name.strip() or "عميلنا العزيز"
    return (
        "أهلاً بك يا {0} في برنامج *{1}* ✅\n\n"
        "تفاصيل اشتراكك:\n"
        "• الباقة: {2}\n"
        "• كود الجهاز: `{3}`\n"
        "• تاريخ الانتهاء: *{4}*\n\n"
        "كود التفعيل الخاص بك (انسخ الكود بالكامل والصقه في نافذة التفعيل داخل البرنامج):\n"
        "{5}\n\n"
        "خطوات التفعيل (بدون إنترنت):\n"
        "1. افتح برنامج {1}.\n"
        "2. اضغط على «الترخيص والتفعيل» بالأعلى.\n"
        "3. الصق كود التفعيل واضغط «تفعيل البرنامج».\n\n"
        "للدعم الفني والتجديد في أي وقت (واتساب): {6}"
    ).format(
        greeting_name,
        APP_PRODUCT_NAME,
        plan_label,
        hwid,
        expiry_date,
        license_key,
        SUPPORT_WHATSAPP_NUMBER,
    )


def append_customer_log(
    csv_path: str,
    name: str,
    phone: str,
    hwid: str,
    plan: str,
    expiry: str,
    issue_date: Optional[str] = None,
) -> None:
    """Append an issued license record to customers_log.csv (UTF-8-SIG for Excel)."""
    os.makedirs(os.path.dirname(os.path.abspath(csv_path)), exist_ok=True)
    file_exists = os.path.isfile(csv_path) and os.path.getsize(csv_path) > 0
    issued = issue_date or date.today().isoformat()

    mode = "a" if file_exists else "w"
    encoding = "utf-8" if file_exists else "utf-8-sig"
    with open(csv_path, mode, encoding=encoding, newline="") as fh:
        writer = csv.writer(fh)
        if not file_exists:
            writer.writerow(CSV_HEADERS)
        writer.writerow([name.strip(), phone.strip(), hwid.strip(), plan.strip(), expiry.strip(), issued])


def load_customer_log(csv_path: str) -> List[List[str]]:
    """Load all rows from customers_log.csv (newest first)."""
    if not os.path.isfile(csv_path):
        return []
    rows: List[List[str]] = []
    try:
        with open(csv_path, "r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.reader(fh)
            header = next(reader, None)
            if header is None:
                return []
            for row in reader:
                if row and any(cell.strip() for cell in row):
                    padded = (row + [""] * 6)[:6]
                    rows.append(padded)
    except OSError:
        return []
    rows.reverse()
    return rows


class KeygenMainWindow(QMainWindow):
    """Arabic RTL Admin Keygen Window for the owner of PrintFlow Pro."""

    def __init__(
        self,
        private_key_path: str = DEFAULT_PRIVATE_KEY_PATH,
        csv_path: str = CUSTOMERS_LOG_CSV,
    ) -> None:
        super().__init__()
        self.setLayoutDirection(Qt.RightToLeft)
        self.setWindowTitle("{0} — أداة إصدار التراخيص (خاصة بالمالك فقط)".format(APP_PRODUCT_NAME))
        self.resize(860, 680)
        self.setMinimumSize(740, 580)

        self._private_key_path = private_key_path
        self._csv_path = csv_path
        self._last_key: str = ""
        self._last_whatsapp_msg: str = ""

        self._build_ui()
        self._update_key_status_label()
        self._refresh_customers_table()

    def _build_ui(self) -> None:
        central = QWidget()
        central.setLayoutDirection(Qt.RightToLeft)
        self.setCentralWidget(central)

        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header Bar
        header = QFrame()
        header.setObjectName("HeaderBar")
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(16, 10, 16, 10)

        title = QLabel("{0} — لوحة إصدار أكواد التفعيل (Admin Keygen)".format(APP_PRODUCT_NAME))
        title.setObjectName("HeaderTitle")

        self.key_status_badge = QLabel("")
        h_layout.addWidget(title)
        h_layout.addStretch(1)
        h_layout.addWidget(self.key_status_badge)
        root.addWidget(header)

        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(14, 12, 14, 12)
        body_layout.setSpacing(10)

        self.tabs = QTabWidget()
        self.tabs.setLayoutDirection(Qt.RightToLeft)
        self.tabs.addTab(self._build_generator_tab(), "إصدار كود تفعيل جديد")
        self.tabs.addTab(self._build_customers_tab(), "سجل العملاء والتجديدات")
        body_layout.addWidget(self.tabs, 1)

        root.addWidget(body, 1)

    def _build_generator_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(12)

        # 1. Customer & Plan Form
        form_group = QGroupBox("بيانات العميل والاشتراك")
        form = QFormLayout(form_group)
        form.setLabelAlignment(Qt.AlignRight)
        form.setSpacing(10)

        self.customer_name_edit = QLineEdit()
        self.customer_name_edit.setPlaceholderText("مثال: مكتبة النور — فرع جامعة القاهرة")
        form.addRow("اسم العميل / المكتبة:", self.customer_name_edit)

        self.customer_phone_edit = QLineEdit()
        self.customer_phone_edit.setPlaceholderText("مثال: 010xxxxxxxx (لحفظه في سجل التجديدات)")
        form.addRow("رقم هاتف / واتساب العميل:", self.customer_phone_edit)

        self.hwid_edit = QLineEdit()
        self.hwid_edit.setPlaceholderText("PF-XXXX-XXXX-XXXX")
        self.hwid_edit.setStyleSheet("font-family: 'Consolas', 'Courier New', monospace; font-weight: bold;")
        form.addRow("كود الجهاز (Machine ID):", self.hwid_edit)

        plan_row = QHBoxLayout()
        self.plan_combo = QComboBox()
        self.plan_combo.addItem("7 أيام تجربة", PLAN_TRIAL)
        self.plan_combo.addItem("6 شهور (180 يوم)", PLAN_6M)
        self.plan_combo.addItem("سنة (365 يوم)", PLAN_12M)
        self.plan_combo.addItem("تاريخ مخصص", PLAN_CUSTOM)
        self.plan_combo.setCurrentIndex(2)  # Default: 1 Year
        self.plan_combo.currentIndexChanged.connect(self._on_plan_changed)

        self.custom_date_edit = QDateEdit()
        self.custom_date_edit.setCalendarPopup(True)
        self.custom_date_edit.setDisplayFormat("yyyy-MM-dd")
        self.custom_date_edit.setDate(QDate.currentDate().addDays(365))
        self.custom_date_edit.setEnabled(False)

        plan_row.addWidget(self.plan_combo, 1)
        plan_row.addWidget(QLabel("تاريخ الانتهاء المخصص:"))
        plan_row.addWidget(self.custom_date_edit)
        form.addRow("مدة الاشتراك:", plan_row)

        self.preview_exp_label = QLabel("")
        self.preview_exp_label.setStyleSheet("color: #1D4ED8; font-weight: bold;")
        form.addRow("تاريخ الانتهاء المحسوب:", self.preview_exp_label)
        self._on_plan_changed()

        layout.addWidget(form_group)

        # Generate button row
        gen_row = QHBoxLayout()
        self.generate_btn = QPushButton("توليد كود التفعيل وحفظ في السجل")
        self.generate_btn.setObjectName("PrimaryPrintBtn")
        self.generate_btn.clicked.connect(self._on_generate_clicked)

        self.init_keys_btn = QPushButton("إنشاء مفتاح خاص لأول مرة (private_key.pem)")
        self.init_keys_btn.clicked.connect(self._on_init_keys_clicked)

        gen_row.addWidget(self.generate_btn)
        gen_row.addWidget(self.init_keys_btn)
        gen_row.addStretch(1)
        layout.addLayout(gen_row)

        # 2. Output License Key & WhatsApp Message
        out_group = QGroupBox("كود التفعيل المُوقّع رقمياً")
        out_layout = QVBoxLayout(out_group)
        out_layout.setSpacing(8)

        self.output_key_edit = QPlainTextEdit()
        self.output_key_edit.setReadOnly(True)
        self.output_key_edit.setMaximumHeight(95)
        self.output_key_edit.setPlaceholderText("سيظهر كود التفعيل هنا بعد الضغط على «توليد كود التفعيل»...")
        self.output_key_edit.setStyleSheet(
            "font-family: 'Consolas', 'Courier New', monospace; font-size: 10pt; background-color: #F8FAFC;"
        )
        out_layout.addWidget(self.output_key_edit)

        copy_row = QHBoxLayout()
        self.copy_key_btn = QPushButton("نسخ الكود")
        self.copy_key_btn.setObjectName("ActionBlueBtn")
        self.copy_key_btn.setEnabled(False)
        self.copy_key_btn.clicked.connect(self._on_copy_key)

        self.copy_whatsapp_btn = QPushButton("نسخ رسالة واتساب للعميل")
        self.copy_whatsapp_btn.setObjectName("PrimaryPrintBtn")
        self.copy_whatsapp_btn.setEnabled(False)
        self.copy_whatsapp_btn.clicked.connect(self._on_copy_whatsapp_msg)

        copy_row.addWidget(self.copy_key_btn)
        copy_row.addWidget(self.copy_whatsapp_btn)
        copy_row.addStretch(1)
        out_layout.addLayout(copy_row)

        layout.addWidget(out_group)
        layout.addStretch(1)
        return tab

    def _build_customers_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(8)

        bar = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("بحث بالاسم أو الهاتف أو كود الجهاز...")
        self.search_edit.textChanged.connect(self._refresh_customers_table)

        refresh_btn = QPushButton("تحديث السجل")
        refresh_btn.clicked.connect(self._refresh_customers_table)

        bar.addWidget(self.search_edit, 1)
        bar.addWidget(refresh_btn)
        layout.addLayout(bar)

        self.customers_table = QTableWidget(0, 6)
        self.customers_table.setLayoutDirection(Qt.RightToLeft)
        self.customers_table.setHorizontalHeaderLabels(CSV_HEADERS_AR)
        self.customers_table.setAlternatingRowColors(True)
        self.customers_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.customers_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.customers_table.verticalHeader().setVisible(False)

        hdr = self.customers_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.Stretch)
        for col in range(1, 6):
            hdr.setSectionResizeMode(col, QHeaderView.ResizeToContents)

        layout.addWidget(self.customers_table, 1)

        path_lbl = QLabel("مسار ملف السجل: {0}".format(self._csv_path))
        path_lbl.setStyleSheet("color: #475569; font-size: 9pt;")
        layout.addWidget(path_lbl)
        return tab

    def _update_key_status_label(self) -> None:
        exists = os.path.isfile(self._private_key_path)
        if exists:
            self.key_status_badge.setText("المفتاح الخاص جاهز ✔")
            self.key_status_badge.setObjectName("LicenseBadgeActive")
            self.init_keys_btn.setVisible(False)
        else:
            self.key_status_badge.setText("المفتاح الخاص غير موجود ✖")
            self.key_status_badge.setObjectName("LicenseBadgeError")
            self.init_keys_btn.setVisible(True)
        style = self.key_status_badge.style()
        if style is not None:
            style.unpolish(self.key_status_badge)
            style.polish(self.key_status_badge)

    def _on_plan_changed(self) -> None:
        plan = str(self.plan_combo.currentData() or PLAN_12M)
        is_custom = plan == PLAN_CUSTOM
        self.custom_date_edit.setEnabled(is_custom)
        if is_custom:
            exp = self.custom_date_edit.date().toString("yyyy-MM-dd")
        else:
            exp = compute_expiry_for_plan(plan)
            self.custom_date_edit.setDate(QDate.fromString(exp, "yyyy-MM-dd"))
        self.preview_exp_label.setText(exp)

    def _on_init_keys_clicked(self) -> None:
        if os.path.isfile(self._private_key_path):
            QMessageBox.information(
                self,
                "المفتاح موجود بالفعل",
                "ملف private_key.pem موجود بالفعل ولا يُنصح باستبداله حتى لا تتعطل أكواد العملاء السابقين.",
            )
            return

        reply = QMessageBox.question(
            self,
            "إنشاء مفتاح التشفير الخاص",
            "سيتم إنشاء ملف private_key.pem داخل مجلد admin_keygen/ "
            "وتحديث المفتاح العام (EMBEDDED_PUBLIC_KEY_PEM) تلقائياً في core/licensing.py.\n\n"
            "تذكّر: أعد بناء البرنامج (build.bat) بعد إنشاء المفتاح، واحتفظ بـ private_key.pem في مكان آمن.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes,
        )
        if reply != QMessageBox.Yes:
            return

        try:
            priv_pem, pub_pem = generate_ecdsa_p256_keypair()
            os.makedirs(os.path.dirname(os.path.abspath(self._private_key_path)), exist_ok=True)
            with open(self._private_key_path, "w", encoding="ascii") as fh:
                fh.write(priv_pem)
            update_embedded_public_key(pub_pem)
            self._update_key_status_label()
            QMessageBox.information(
                self,
                "تم بنجاح",
                "تم إنشاء private_key.pem وتحديث المفتاح العام في core/licensing.py بنجاح.\n"
                "الآن قم بتشغيل build.bat لإنتاج نسخة العملاء المرتبطة بهذا المفتاح.",
            )
        except Exception as exc:
            QMessageBox.critical(self, "خطأ", "تعذر إنشاء المفاتيح:\n{0}".format(exc))

    def _on_generate_clicked(self) -> None:
        if not os.path.isfile(self._private_key_path):
            QMessageBox.warning(
                self,
                "المفتاح الخاص مفقود",
                "لم يتم العثور على private_key.pem.\n"
                "اضغط على «إنشاء مفتاح خاص لأول مرة» أو شغّل:\n"
                "python admin_keygen/generate_keys.py --write-public",
            )
            return

        customer = self.customer_name_edit.text().strip()
        if not customer:
            QMessageBox.warning(self, "بيانات ناقصة", "يرجى إدخال اسم العميل أو المكتبة.")
            self.customer_name_edit.setFocus()
            return

        phone = self.customer_phone_edit.text().strip()
        raw_hwid = self.hwid_edit.text().strip()
        hwid = normalize_hwid(raw_hwid)
        if not is_valid_hwid_format(hwid):
            QMessageBox.warning(
                self,
                "كود جهاز غير صالح",
                "يرجى إدخال كود جهاز صحيح بصيغة: PF-XXXX-XXXX-XXXX",
            )
            self.hwid_edit.setFocus()
            return
        self.hwid_edit.setText(hwid)

        plan = str(self.plan_combo.currentData() or PLAN_12M)
        if plan == PLAN_CUSTOM:
            expiry_str = self.custom_date_edit.date().toString("yyyy-MM-dd")
        else:
            expiry_str = compute_expiry_for_plan(plan)
        self.preview_exp_label.setText(expiry_str)

        try:
            with open(self._private_key_path, "r", encoding="ascii") as fh:
                priv_pem = fh.read()
            signed_key = create_signed_license_key(
                hwid=hwid,
                expiry_date=expiry_str,
                plan=plan,
                customer=customer,
                private_key_pem=priv_pem,
            )
        except Exception as exc:
            QMessageBox.critical(self, "فشل التوقيع", "تعذر توليد كود التفعيل:\n{0}".format(exc))
            return

        plan_label = PLAN_LABELS.get(plan, plan)
        self._last_key = signed_key
        self._last_whatsapp_msg = format_whatsapp_customer_message(
            customer_name=customer,
            hwid=hwid,
            plan_label=plan_label,
            expiry_date=expiry_str,
            license_key=signed_key,
        )

        self.output_key_edit.setPlainText(signed_key)
        self.copy_key_btn.setEnabled(True)
        self.copy_whatsapp_btn.setEnabled(True)

        try:
            append_customer_log(
                csv_path=self._csv_path,
                name=customer,
                phone=phone,
                hwid=hwid,
                plan=plan,
                expiry=expiry_str,
                issue_date=datetime.now().strftime("%Y-%m-%d"),
            )
            self._refresh_customers_table()
        except OSError as exc:
            QMessageBox.warning(
                self,
                "تنبيه حفظ السجل",
                "تم توليد الكود بنجاح، لكن تعذر الكتابة في customers_log.csv:\n{0}".format(exc),
            )

    def _on_copy_key(self) -> None:
        if not self._last_key:
            return
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(self._last_key)
        QMessageBox.information(self, "تم النسخ", "تم نسخ كود التفعيل إلى الحافظة.")

    def _on_copy_whatsapp_msg(self) -> None:
        if not self._last_whatsapp_msg:
            return
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(self._last_whatsapp_msg)
        QMessageBox.information(
            self,
            "تم النسخ",
            "تم نسخ رسالة الواتساب الجاهزة للعميل. الصقها مباشرة في محادثة واتساب.",
        )

    def _refresh_customers_table(self) -> None:
        query = self.search_edit.text().strip().lower() if hasattr(self, "search_edit") else ""
        rows = load_customer_log(self._csv_path)
        if query:
            rows = [r for r in rows if any(query in cell.lower() for cell in r)]

        self.customers_table.setRowCount(0)
        for row_data in rows:
            r_idx = self.customers_table.rowCount()
            self.customers_table.insertRow(r_idx)
            for c_idx, val in enumerate(row_data):
                display = PLAN_LABELS.get(val, val) if c_idx == 3 else val
                item = QTableWidgetItem(display)
                if c_idx in (1, 2, 3, 4, 5):
                    item.setTextAlignment(Qt.AlignCenter)
                self.customers_table.setItem(r_idx, c_idx, item)


def main() -> int:
    if hasattr(Qt, "AA_EnableHighDpiScaling"):
        QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    if hasattr(Qt, "AA_UseHighDpiPixmaps"):
        QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)

    app = QApplication(sys.argv)
    app.setApplicationName("{0} Admin Keygen".format(APP_PRODUCT_NAME))
    app.setLayoutDirection(Qt.RightToLeft)
    app.setFont(get_arabic_app_font())
    app.setStyleSheet(APP_STYLESHEET)

    win = KeygenMainWindow()
    win.show()
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())
