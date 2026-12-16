# -*- coding: utf-8 -*-
"""Tests for branch config.json persistence, converter utilities, and SumatraPDF CLI."""
from __future__ import annotations

import os
import zipfile

from core.config import AppConfig, ConfigManager
from core.converter import (
    cleanup_temp_dir,
    collect_supported_files,
    estimate_docx_pages,
    get_file_type_label,
)
from core.models import COLOR_BW, COLOR_COLOR, DUPLEX_LONG, DUPLEX_SIMPLEX
from core.printer_manager import (
    JOB_STATUS_PAPEROUT,
    PRINTER_ATTRIBUTE_WORK_OFFLINE,
    PRINTER_STATUS_DOOR_OPEN,
    PRINTER_STATUS_OFFLINE,
    PRINTER_STATUS_PAPER_OUT,
    PRINTER_STATUS_PRINTING,
    PRINTER_STATUS_TONER_LOW,
    PrinterManager,
    build_sumatra_command,
    build_sumatra_settings,
    decode_printer_status,
    format_command_for_log,
)


def test_config_defaults_and_utf8_roundtrip(tmp_path) -> None:
    cfg_path = os.path.join(str(tmp_path), "config.json")
    mgr = ConfigManager(config_path=cfg_path)
    cfg = mgr.load()

    assert os.path.isfile(cfg_path)
    assert len(cfg.presets) == 3
    names = [p.name for p in cfg.presets]
    assert "مذكرة داخلي (وش وضهر - أبيض وأسود)" in names
    assert "غلاف (وش واحد - ألوان)" in names
    assert "ورقة امتحان / ملخص (وش واحد - أبيض وأسود)" in names

    cfg.branch_name = "فرع كلية الهندسة"
    cfg.default_bw_printers = ["HP LaserJet M608", "Ricoh MP 5055"]
    cfg.default_color_printers = ["Epson L805 Color"]
    mgr.save(cfg)

    reloaded = mgr.load()
    assert reloaded.branch_name == "فرع كلية الهندسة"
    assert reloaded.default_bw_printers == ["HP LaserJet M608", "Ricoh MP 5055"]
    assert reloaded.default_color_printers == ["Epson L805 Color"]


def test_config_corrupt_json_recovers_cleanly(tmp_path) -> None:
    cfg_path = os.path.join(str(tmp_path), "config.json")
    with open(cfg_path, "w", encoding="utf-8") as fh:
        fh.write("{corrupt json!!!")

    mgr = ConfigManager(config_path=cfg_path)
    cfg = mgr.load()
    assert isinstance(cfg, AppConfig)
    assert len(cfg.presets) == 3
    assert os.path.isfile(cfg_path + ".bak")


def test_collect_supported_files_recursive_and_arabic_names(tmp_path) -> None:
    sub = tmp_path / "مذكرات الترم الأول"
    sub.mkdir()
    (sub / "مذكرة 1.pdf").write_bytes(b"%PDF-1.4")
    (sub / "مذكرة 10.pdf").write_bytes(b"%PDF-1.4")
    (sub / "مذكرة 2.pdf").write_bytes(b"%PDF-1.4")
    (sub / "~$مذكرة مؤقتة.docx").write_bytes(b"lock")
    (sub / "ملخص الفيزياء.docx").write_bytes(b"zip")
    (sub / "غلاف الكتاب.png").write_bytes(b"png")
    (sub / "readme.txt").write_text("ignore", encoding="utf-8")

    found = collect_supported_files([str(tmp_path)])
    basenames = [os.path.basename(p) for p in found]

    assert "~$مذكرة مؤقتة.docx" not in basenames
    assert "readme.txt" not in basenames
    assert basenames == [
        "غلاف الكتاب.png",
        "مذكرة 1.pdf",
        "مذكرة 2.pdf",
        "مذكرة 10.pdf",
        "ملخص الفيزياء.docx",
    ]
    assert get_file_type_label(found[0]) == "صورة (PNG)"


def test_estimate_docx_pages_from_app_xml(tmp_path) -> None:
    docx_file = tmp_path / "lecture.docx"
    app_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
        "<Pages>42</Pages></Properties>"
    )
    with zipfile.ZipFile(str(docx_file), "w") as zf:
        zf.writestr("docProps/app.xml", app_xml)

    assert estimate_docx_pages(str(docx_file)) == 42


def test_cleanup_temp_dir_preserves_gitkeep(tmp_path) -> None:
    (tmp_path / ".gitkeep").write_text("keep", encoding="utf-8")
    (tmp_path / "docx_123.pdf").write_bytes(b"pdf")
    sub = tmp_path / "lo_abc"
    sub.mkdir()
    (sub / "temp.pdf").write_bytes(b"pdf")

    removed = cleanup_temp_dir(str(tmp_path))
    assert removed == 2
    assert (tmp_path / ".gitkeep").exists()
    assert not (tmp_path / "docx_123.pdf").exists()
    assert not sub.exists()


def test_decode_printer_status_all_critical_flags() -> None:
    # Online ready
    ok, offline, err, txt = decode_printer_status(0, 0, 0)
    assert ok is True and offline is False and err is False
    assert "جاهزة" in txt

    # Printing + Toner low -> still healthy
    ok, offline, err, txt = decode_printer_status(
        PRINTER_STATUS_PRINTING | PRINTER_STATUS_TONER_LOW, 0, 0
    )
    assert ok is True
    assert "جاري الطباعة" in txt
    assert "الحبر منخفض" in txt

    # Work offline attribute
    ok, offline, err, txt = decode_printer_status(0, PRINTER_ATTRIBUTE_WORK_OFFLINE, 0)
    assert ok is False and offline is True
    assert "Offline" in txt

    # Offline + Paper Out + Door Open
    ok, offline, err, txt = decode_printer_status(
        PRINTER_STATUS_OFFLINE | PRINTER_STATUS_PAPER_OUT | PRINTER_STATUS_DOOR_OPEN, 0, 0
    )
    assert ok is False and offline is True and err is True
    assert "نفد الورق" in txt
    assert "باب الطابعة مفتوح" in txt

    # Spooler job reports paper out even when printer status is 0
    ok, offline, err, txt = decode_printer_status(0, 0, JOB_STATUS_PAPEROUT)
    assert ok is False and err is True
    assert "نفد الورق" in txt


def test_sumatra_cli_arabic_paths_and_settings() -> None:
    single_settings = build_sumatra_settings(
        copies=1,
        duplex=DUPLEX_LONG,
        color=COLOR_BW,
    )
    assert single_settings == "fit,duplexlong,monochrome,1x"

    settings = build_sumatra_settings(
        copies=50,
        duplex=DUPLEX_LONG,
        color=COLOR_BW,
    )
    assert settings == "fit,duplexlong,monochrome,collate,50x"

    color_settings = build_sumatra_settings(
        copies=3,
        duplex=DUPLEX_SIMPLEX,
        color=COLOR_COLOR,
    )
    assert color_settings == "fit,simplex,color,collate,3x"

    cmd = build_sumatra_command(
        sumatra_path=r"C:\Print Shop\bin\SumatraPDF.exe",
        printer_name="طابعة الليزر الرئيسية - HP 01",
        pdf_path=r"/tmp/مذكرة الفيزياء 2026 (نسخة نهائية).pdf",
        copies=50,
        duplex=DUPLEX_LONG,
        color=COLOR_BW,
    )
    assert cmd[1] == "-print-to"
    assert cmd[2] == "طابعة الليزر الرئيسية - HP 01"
    assert cmd[3] == "-print-settings"
    assert cmd[4] == "fit,duplexlong,monochrome,collate,50x"
    assert cmd[5] == "-silent"
    assert "مذكرة الفيزياء 2026 (نسخة نهائية).pdf" in cmd[6]

    formatted = format_command_for_log(cmd)
    assert '"طابعة الليزر الرئيسية - HP 01"' in formatted
    assert "fit,duplexlong,monochrome,collate,50x" in formatted


def test_printer_manager_blocks_missing_sumatra(tmp_path) -> None:
    mgr = PrinterManager(sumatra_path=str(tmp_path / "missing_sumatra.exe"))
    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(b"%PDF-1.4")

    res = mgr.print_pdf(pdf_path=str(pdf), printer_name="HP-1")
    assert res.success is False
    assert "SumatraPDF.exe" in res.message


def test_convert_rgba_png_with_arabic_name_to_pdf(tmp_path) -> None:
    """Verify transparent RGBA PNG with Arabic filename converts cleanly to PDF."""
    import pytest

    Image = pytest.importorskip("PIL.Image")
    from core.converter import convert_image_to_pdf

    img_path = tmp_path / "غلاف المذكرة (شفاف).png"
    img = Image.new("RGBA", (200, 300), (255, 0, 0, 128))
    img.save(str(img_path), format="PNG")

    temp_dir = str(tmp_path / "temp")
    out_pdf = convert_image_to_pdf(str(img_path), temp_dir)
    assert os.path.isfile(out_pdf)
    assert os.path.getsize(out_pdf) > 0
    with open(out_pdf, "rb") as fh:
        assert fh.read(4) == b"%PDF"


def test_printer_manager_refuses_offline_printer_and_dispatches_healthy(
    tmp_path, monkeypatch
) -> None:
    """Verify PrinterManager blocks failed printers and passes exact UTF-8 args to SumatraPDF."""
    from core.models import PrinterInfo
    import core.printer_manager as pm_mod

    fake_sumatra = tmp_path / "SumatraPDF.exe"
    fake_sumatra.write_bytes(b"MZ")
    pdf_file = tmp_path / "ملخص رياضيات 2026.pdf"
    pdf_file.write_bytes(b"%PDF-1.4")

    mgr = PrinterManager(sumatra_path=str(fake_sumatra))
    monkeypatch.setattr(mgr, "is_win32_available", lambda: True)

    # 1. Offline / Paper Out printer MUST be blocked before subprocess runs
    monkeypatch.setattr(
        mgr,
        "check_printer_health",
        lambda name: PrinterInfo(
            name=name, is_healthy=False, is_offline=True, status_text="نفد الورق"
        ),
    )
    blocked_res = mgr.print_pdf(pdf_path=str(pdf_file), printer_name="HP-Offline")
    assert blocked_res.success is False
    assert "نفد الورق" in blocked_res.message

    # 2. Healthy printer invokes subprocess.run with shell=False and exact SumatraPDF CLI flags
    monkeypatch.setattr(
        mgr,
        "check_printer_health",
        lambda name: PrinterInfo(
            name=name, is_healthy=True, status_text="جاهزة (متصلة)"
        ),
    )

    captured = {}

    class _DummyCompleted:
        returncode = 0
        stdout = b""
        stderr = b""

    def _fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["kwargs"] = kwargs
        return _DummyCompleted()

    monkeypatch.setattr(pm_mod.subprocess, "run", _fake_run)

    ok_res = mgr.print_pdf(
        pdf_path=str(pdf_file),
        printer_name="طابعة 01 - HP",
        copies=25,
        duplex=DUPLEX_LONG,
        color=COLOR_BW,
    )
    assert ok_res.success is True
    assert captured["kwargs"]["shell"] is False
    assert captured["cmd"][0] == os.path.normpath(str(fake_sumatra))
    assert captured["cmd"][1:6] == [
        "-print-to",
        "طابعة 01 - HP",
        "-print-settings",
        "fit,duplexlong,monochrome,collate,25x",
        "-silent",
    ]
    assert captured["cmd"][6] == os.path.normpath(os.path.abspath(str(pdf_file)))

