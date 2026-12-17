# -*- coding: utf-8 -*-
"""High-contrast Arabic RTL theme & font configuration for PyQt5 (Win7/10/11)."""
from __future__ import annotations

from PyQt5.QtGui import QFont


def get_arabic_app_font() -> QFont:
    """Return a clean Arabic-friendly font pre-installed on Windows 7, 10, and 11."""
    font = QFont("Segoe UI", 10)
    font.setStyleHint(QFont.SansSerif)
    return font


APP_STYLESHEET = """
QMainWindow, QDialog {
    background-color: #F1F5F9;
    color: #0F172A;
    font-family: "Segoe UI", "Tahoma", "Arial";
    font-size: 10pt;
}

QFrame#HeaderBar {
    background-color: #0F172A;
    border-bottom: 3px solid #2563EB;
}

QLabel#HeaderTitle {
    color: #FFFFFF;
    font-size: 15pt;
    font-weight: bold;
}

QLabel#BranchBadge {
    background-color: #1E3A8A;
    color: #E0F2FE;
    border: 1px solid #3B82F6;
    border-radius: 6px;
    padding: 4px 12px;
    font-weight: bold;
    font-size: 10pt;
}

QLabel#HeaderStats {
    color: #CBD5E1;
    font-size: 10pt;
    font-weight: bold;
}

QGroupBox {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-radius: 8px;
    margin-top: 14px;
    padding: 12px 10px 10px 10px;
    font-weight: bold;
    color: #0F172A;
}

QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top right;
    right: 12px;
    padding: 0 8px;
    background-color: #FFFFFF;
    color: #1E293B;
    font-size: 10.5pt;
    font-weight: bold;
}

QPushButton {
    background-color: #E2E8F0;
    color: #0F172A;
    border: 1px solid #94A3B8;
    border-radius: 6px;
    padding: 8px 14px;
    font-weight: bold;
    font-size: 10pt;
    min-height: 22px;
}

QPushButton:hover {
    background-color: #CBD5E1;
    border-color: #64748B;
}

QPushButton:pressed {
    background-color: #94A3B8;
}

QPushButton:disabled {
    background-color: #E2E8F0;
    color: #94A3B8;
    border-color: #CBD5E1;
}

QPushButton#PrimaryPrintBtn {
    background-color: #059669;
    color: #FFFFFF;
    border: 2px solid #047857;
    border-radius: 8px;
    padding: 12px 28px;
    font-size: 13pt;
    font-weight: bold;
    min-height: 30px;
}

QPushButton#PrimaryPrintBtn:hover {
    background-color: #047857;
}

QPushButton#PrimaryPrintBtn:pressed {
    background-color: #065F46;
}

QPushButton#PrimaryPrintBtn:disabled {
    background-color: #A7F3D0;
    border-color: #6EE7B7;
    color: #065F46;
}

QPushButton#DangerBtn {
    background-color: #DC2626;
    color: #FFFFFF;
    border: 2px solid #B91C1C;
    border-radius: 8px;
    padding: 10px 18px;
    font-size: 11pt;
    font-weight: bold;
}

QPushButton#DangerBtn:hover {
    background-color: #B91C1C;
}

QPushButton#DangerBtn:disabled {
    background-color: #FCA5A5;
    border-color: #F87171;
    color: #7F1D1D;
}

QPushButton#ActionBlueBtn {
    background-color: #1D4ED8;
    color: #FFFFFF;
    border: 1px solid #1E40AF;
    border-radius: 6px;
    padding: 8px 16px;
    font-weight: bold;
}

QPushButton#ActionBlueBtn:hover {
    background-color: #1E40AF;
}

QPushButton#HeaderSettingsBtn {
    background-color: #334155;
    color: #FFFFFF;
    border: 1px solid #64748B;
    border-radius: 6px;
    padding: 7px 14px;
    font-weight: bold;
}

QPushButton#HeaderSettingsBtn:hover {
    background-color: #475569;
}

QPushButton[presetRole="bw"] {
    background-color: #1E293B;
    color: #FFFFFF;
    border: 2px solid #0F172A;
    border-radius: 8px;
    padding: 10px 16px;
    font-size: 10.5pt;
    font-weight: bold;
    min-height: 28px;
}

QPushButton[presetRole="bw"]:hover {
    background-color: #334155;
    border-color: #2563EB;
}

QPushButton[presetRole="color"] {
    background-color: #B45309;
    color: #FFFFFF;
    border: 2px solid #92400E;
    border-radius: 8px;
    padding: 10px 16px;
    font-size: 10.5pt;
    font-weight: bold;
    min-height: 28px;
}

QPushButton[presetRole="color"]:hover {
    background-color: #D97706;
    border-color: #78350F;
}

QPushButton[presetRole="manual"] {
    background-color: #0369A1;
    color: #FFFFFF;
    border: 2px solid #075985;
    border-radius: 8px;
    padding: 10px 16px;
    font-size: 10.5pt;
    font-weight: bold;
    min-height: 28px;
}

QPushButton[presetRole="manual"]:hover {
    background-color: #0284C7;
}

QTableWidget {
    background-color: #FFFFFF;
    alternate-background-color: #F8FAFC;
    gridline-color: #CBD5E1;
    border: 1px solid #94A3B8;
    border-radius: 6px;
    selection-background-color: #DBEAFE;
    selection-color: #0F172A;
    font-size: 10pt;
}

QHeaderView::section {
    background-color: #1E293B;
    color: #FFFFFF;
    padding: 8px 6px;
    border: 1px solid #334155;
    font-weight: bold;
    font-size: 9.5pt;
}

QListWidget {
    background-color: #FFFFFF;
    border: 1px solid #94A3B8;
    border-radius: 6px;
    font-size: 10pt;
    padding: 4px;
}

QListWidget::item {
    padding: 8px 6px;
    border-bottom: 1px solid #E2E8F0;
    border-radius: 4px;
    margin-bottom: 2px;
}

QListWidget::item:selected {
    background-color: #DBEAFE;
    color: #0F172A;
}

QComboBox, QSpinBox, QLineEdit {
    background-color: #FFFFFF;
    color: #0F172A;
    border: 1px solid #94A3B8;
    border-radius: 5px;
    padding: 4px 8px;
    min-height: 24px;
    font-size: 9.5pt;
}

QComboBox:focus, QSpinBox:focus, QLineEdit:focus {
    border: 2px solid #2563EB;
}

QProgressBar {
    background-color: #E2E8F0;
    border: 1px solid #94A3B8;
    border-radius: 6px;
    text-align: center;
    font-weight: bold;
    color: #0F172A;
    min-height: 24px;
}

QProgressBar::chunk {
    background-color: #10B981;
    border-radius: 5px;
}

QFrame#DropBanner {
    background-color: #EFF6FF;
    border: 2px dashed #3B82F6;
    border-radius: 8px;
    padding: 8px;
}

QLabel#DropBannerText {
    color: #1E40AF;
    font-weight: bold;
    font-size: 10pt;
}

QLabel#BalancePreview {
    background-color: #F8FAFC;
    border: 1px solid #CBD5E1;
    border-radius: 6px;
    padding: 8px;
    color: #1E293B;
    font-size: 9.5pt;
}

QPlainTextEdit#LogView {
    background-color: #0F172A;
    color: #E2E8F0;
    border: 1px solid #334155;
    border-radius: 6px;
    font-family: "Consolas", "Courier New", monospace;
    font-size: 9pt;
}

QCheckBox {
    spacing: 8px;
    font-weight: bold;
    color: #1E293B;
}

QCheckBox::indicator {
    width: 18px;
    height: 18px;
}

QTabWidget::pane {
    border: 1px solid #CBD5E1;
    background-color: #FFFFFF;
    border-radius: 6px;
}

QTabBar::tab {
    background-color: #E2E8F0;
    color: #1E293B;
    padding: 8px 16px;
    border: 1px solid #CBD5E1;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    font-weight: bold;
    margin-left: 4px;
}

QTabBar::tab:selected {
    background-color: #FFFFFF;
    color: #1D4ED8;
    border-bottom-color: #FFFFFF;
}

QLabel#LicenseBadgeActive {
    background-color: #064E3B;
    color: #A7F3D0;
    border: 1px solid #10B981;
    border-radius: 6px;
    padding: 4px 10px;
    font-weight: bold;
    font-size: 9.5pt;
}

QLabel#LicenseBadgeWarn {
    background-color: #78350F;
    color: #FEF3C7;
    border: 1px solid #F59E0B;
    border-radius: 6px;
    padding: 4px 10px;
    font-weight: bold;
    font-size: 9.5pt;
}

QLabel#LicenseBadgeError {
    background-color: #7F1D1D;
    color: #FEE2E2;
    border: 1px solid #EF4444;
    border-radius: 6px;
    padding: 4px 10px;
    font-weight: bold;
    font-size: 9.5pt;
}

QFrame#LicenseWarningBanner {
    background-color: #FEF3C7;
    border-bottom: 2px solid #F59E0B;
}

QFrame#LicenseExpiredBanner {
    background-color: #FEE2E2;
    border-bottom: 2px solid #DC2626;
}

QLabel#LicenseBannerTextWarn {
    color: #92400E;
    font-weight: bold;
    font-size: 10pt;
}

QLabel#LicenseBannerTextError {
    color: #991B1B;
    font-weight: bold;
    font-size: 10pt;
}

QFrame#SupportBadgeFrame {
    background-color: #ECFDF5;
    border: 1px solid #10B981;
    border-radius: 6px;
}

QLabel#SupportBadgeLabel {
    color: #065F46;
    font-weight: bold;
    font-size: 10.5pt;
}

QPushButton#HeaderLicenseBtn {
    background-color: #0F766E;
    color: #FFFFFF;
    border: 1px solid #14B8A6;
    border-radius: 6px;
    padding: 7px 14px;
    font-weight: bold;
}

QPushButton#HeaderLicenseBtn:hover {
    background-color: #115E59;
}
"""

