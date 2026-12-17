# -*- coding: utf-8 -*-
"""Local branch configuration management (config.json) - Python 3.8+ compatible."""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
import sys
from typing import Any, Dict, List, Optional

from core.models import (
    COLOR_BW,
    COLOR_COLOR,
    DUPLEX_LONG,
    DUPLEX_SIMPLEX,
    PresetConfig,
    SCALING_FIT,
    TARGET_GROUP_BW,
    TARGET_GROUP_COLOR,
)


def get_app_dir() -> str:
    """Return application root directory (works in both dev mode and PyInstaller --onedir)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    # core/config.py -> parent is project root
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def get_default_presets() -> List[PresetConfig]:
    """Return the three built-in Arabic academic print shop presets."""
    return [
        PresetConfig(
            id="preset_notes_bw",
            name="مذكرة داخلي (وش وضهر - أبيض وأسود)",
            duplex=DUPLEX_LONG,
            color=COLOR_BW,
            copies=1,
            target_group=TARGET_GROUP_BW,
            scaling=SCALING_FIT,
            shortcut="F1",
        ),
        PresetConfig(
            id="preset_cover_color",
            name="غلاف (وش واحد - ألوان)",
            duplex=DUPLEX_SIMPLEX,
            color=COLOR_COLOR,
            copies=1,
            target_group=TARGET_GROUP_COLOR,
            scaling=SCALING_FIT,
            shortcut="F2",
        ),
        PresetConfig(
            id="preset_exam_bw",
            name="ورقة امتحان / ملخص (وش واحد - أبيض وأسود)",
            duplex=DUPLEX_SIMPLEX,
            color=COLOR_BW,
            copies=1,
            target_group=TARGET_GROUP_BW,
            scaling=SCALING_FIT,
            shortcut="F3",
        ),
    ]


@dataclass
class AppConfig:
    """Persistent per-branch configuration stored in config.json."""

    branch_name: str = "الفرع الرئيسي"
    sumatra_path: str = os.path.join("bin", "SumatraPDF.exe")
    soffice_path: str = ""
    default_bw_printers: List[str] = field(default_factory=list)
    default_color_printers: List[str] = field(default_factory=list)
    max_workers: int = 4
    print_timeout_seconds: int = 300
    auto_clean_temp: bool = True
    enable_page_balancing: bool = True
    enable_copy_splitting: bool = True
    optimize_heavy_pdfs: bool = False
    optimize_dpi: int = 175
    auto_tray_bin: bool = False
    n_up_rtl: bool = True
    presets: List[PresetConfig] = field(default_factory=get_default_presets)

    def resolve_sumatra_path(self, app_dir: Optional[str] = None) -> str:
        """Resolve SumatraPDF.exe path (supports relative paths next to the executable)."""
        base_dir = app_dir if app_dir is not None else get_app_dir()
        raw = (self.sumatra_path or "").strip()
        if not raw:
            raw = os.path.join("bin", "SumatraPDF.exe")
        if os.path.isabs(raw):
            return os.path.normpath(raw)
        return os.path.normpath(os.path.join(base_dir, raw))

    def resolve_temp_dir(self, app_dir: Optional[str] = None) -> str:
        """Return path to the local temp/ directory used for converted PDFs."""
        base_dir = app_dir if app_dir is not None else get_app_dir()
        temp_dir = os.path.join(base_dir, "temp")
        os.makedirs(temp_dir, exist_ok=True)
        return temp_dir

    def to_dict(self) -> Dict[str, Any]:
        return {
            "branch_name": self.branch_name,
            "sumatra_path": self.sumatra_path,
            "soffice_path": self.soffice_path,
            "default_bw_printers": list(self.default_bw_printers),
            "default_color_printers": list(self.default_color_printers),
            "max_workers": int(self.max_workers),
            "print_timeout_seconds": int(self.print_timeout_seconds),
            "auto_clean_temp": bool(self.auto_clean_temp),
            "enable_page_balancing": bool(self.enable_page_balancing),
            "enable_copy_splitting": bool(self.enable_copy_splitting),
            "optimize_heavy_pdfs": bool(self.optimize_heavy_pdfs),
            "optimize_dpi": int(self.optimize_dpi),
            "auto_tray_bin": bool(self.auto_tray_bin),
            "n_up_rtl": bool(self.n_up_rtl),
            "presets": [preset.to_dict() for preset in self.presets],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AppConfig":
        raw_presets = data.get("presets")
        presets: List[PresetConfig] = []
        if isinstance(raw_presets, list) and len(raw_presets) > 0:
            for item in raw_presets:
                if isinstance(item, dict):
                    presets.append(PresetConfig.from_dict(item))
        if not presets:
            presets = get_default_presets()

        bw_printers = data.get("default_bw_printers", [])
        if not isinstance(bw_printers, list):
            bw_printers = []
        color_printers = data.get("default_color_printers", [])
        if not isinstance(color_printers, list):
            color_printers = []

        try:
            max_workers = max(1, min(16, int(data.get("max_workers", 4))))
        except (TypeError, ValueError):
            max_workers = 4

        try:
            timeout = max(30, min(3600, int(data.get("print_timeout_seconds", 300))))
        except (TypeError, ValueError):
            timeout = 300

        try:
            optimize_dpi = max(150, min(200, int(data.get("optimize_dpi", 175))))
        except (TypeError, ValueError):
            optimize_dpi = 175

        return cls(
            branch_name=str(data.get("branch_name") or "الفرع الرئيسي"),
            sumatra_path=str(data.get("sumatra_path") or os.path.join("bin", "SumatraPDF.exe")),
            soffice_path=str(data.get("soffice_path") or ""),
            default_bw_printers=[str(p) for p in bw_printers if str(p).strip()],
            default_color_printers=[str(p) for p in color_printers if str(p).strip()],
            max_workers=max_workers,
            print_timeout_seconds=timeout,
            auto_clean_temp=bool(data.get("auto_clean_temp", True)),
            enable_page_balancing=bool(data.get("enable_page_balancing", True)),
            enable_copy_splitting=bool(data.get("enable_copy_splitting", True)),
            optimize_heavy_pdfs=bool(data.get("optimize_heavy_pdfs", False)),
            optimize_dpi=optimize_dpi,
            auto_tray_bin=bool(data.get("auto_tray_bin", False)),
            n_up_rtl=bool(data.get("n_up_rtl", True)),
            presets=presets,
        )


class ConfigManager:
    """Loads and atomically saves local config.json per branch."""

    def __init__(self, config_path: Optional[str] = None) -> None:
        if config_path is None:
            config_path = os.path.join(get_app_dir(), "config.json")
        self.config_path = os.path.abspath(config_path)

    def load(self) -> AppConfig:
        """Load config.json if it exists; otherwise create and return defaults."""
        if not os.path.isfile(self.config_path):
            config = AppConfig()
            self.save(config)
            return config
        try:
            with open(self.config_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if not isinstance(data, dict):
                return AppConfig()
            return AppConfig.from_dict(data)
        except (OSError, ValueError):
            # Preserve corrupt file as backup and recover with clean defaults
            backup_path = self.config_path + ".bak"
            try:
                if os.path.isfile(self.config_path):
                    os.replace(self.config_path, backup_path)
            except OSError:
                pass
            config = AppConfig()
            self.save(config)
            return config

    def save(self, config: AppConfig) -> None:
        """Save config.json atomically with UTF-8 encoding."""
        parent = os.path.dirname(self.config_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        tmp_path = self.config_path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as fh:
            json.dump(config.to_dict(), fh, ensure_ascii=False, indent=2)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        os.replace(tmp_path, self.config_path)
