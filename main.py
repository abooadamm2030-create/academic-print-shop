# -*- coding: utf-8 -*-
"""Entry point for the Academic Print Shop Batch Printing Desktop Application.

Compatible with Windows 7 SP1, Windows 10, and Windows 11 (32-bit & 64-bit)
running Python 3.8.10 + PyQt5.
"""
from __future__ import annotations

import os
import sys

# Ensure project root is on sys.path both in source mode and frozen builds
_BASE_DIR = (
    os.path.dirname(os.path.abspath(sys.executable))
    if getattr(sys, "frozen", False)
    else os.path.dirname(os.path.abspath(__file__))
)
if _BASE_DIR not in sys.path:
    sys.path.insert(0, _BASE_DIR)

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication

from core.config import ConfigManager
from core.licensing import APP_PRODUCT_NAME, LicenseManager
from ui.main_window import MainWindow
from ui.theme import APP_STYLESHEET, get_arabic_app_font


def main() -> int:
    """Initialize PyQt5 Arabic RTL application and launch PrintFlow Pro."""
    # High-DPI support (safe on Windows 7 SP1, Windows 10, and Windows 11)
    if hasattr(Qt, "AA_EnableHighDpiScaling"):
        QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    if hasattr(Qt, "AA_UseHighDpiPixmaps"):
        QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)

    app = QApplication(sys.argv)
    app.setApplicationName(APP_PRODUCT_NAME)
    app.setLayoutDirection(Qt.RightToLeft)
    app.setFont(get_arabic_app_font())
    app.setStyleSheet(APP_STYLESHEET)

    config_manager = ConfigManager()
    license_manager = LicenseManager()
    window = MainWindow(
        config_manager=config_manager,
        license_manager=license_manager,
    )
    window.show()
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())

