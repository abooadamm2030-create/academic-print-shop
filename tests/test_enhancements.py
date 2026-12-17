# -*- coding: utf-8 -*-
"""Tests for Saved Batches, Heavy PDF Optimizer, Auto-Split Color Cover, and Collate."""
from __future__ import annotations

import os
from typing import Any, List, Tuple

from core.balancer import build_dispatch_plan
from core.batches import BatchFileItem, BatchManager, SavedBatch
import core.converter as converter_mod
from core.models import (
    AUTO_PRINTER,
    COLOR_BW,
    COLOR_COLOR,
    DUPLEX_LONG,
    DUPLEX_SIMPLEX,
    PrintJob,
    TASK_ROLE_BODY,
    TASK_ROLE_COVER,
)


def test_saved_batches_roundtrip_overwrite_delete_and_missing_files(tmp_path) -> None:
    batches_json = os.path.join(str(tmp_path), "batches.json")
    mgr = BatchManager(batches_path=batches_json)

    existing_pdf = tmp_path / "مذكرة التشريح.pdf"
    existing_pdf.write_bytes(b"%PDF-1.4")
    missing_pdf = tmp_path / "مذكرة مفقودة.pdf"

    batch = SavedBatch(
        name="مذكرات فرقة أولى",
        preset_id="preset_notes_bw",
        items=[
            BatchFileItem(
                file_path=str(existing_pdf),
                copies=30,
                duplex=DUPLEX_LONG,
                color=COLOR_BW,
                preset_id="preset_notes_bw",
                split_color_cover=True,
            ),
            BatchFileItem(
                file_path=str(missing_pdf),
                copies=15,
                duplex=DUPLEX_SIMPLEX,
                color=COLOR_COLOR,
            ),
        ],
    )
    saved = mgr.save_batch(batch)
    assert os.path.isfile(batches_json)

    loaded = mgr.load_all()
    assert len(loaded) == 1
    assert loaded[0].name == "مذكرات فرقة أولى"
    assert loaded[0].items[0].split_color_cover is True
    assert loaded[0].items[0].copies == 30

    # Validate missing files detection
    valid, missing = BatchManager.validate_batch_files(loaded[0])
    assert len(valid) == 1
    assert valid[0].file_path == str(existing_pdf)
    assert missing == [str(missing_pdf)]

    # Overwriting by same name replaces without duplicating
    updated = SavedBatch(
        name="مذكرات فرقة أولى",
        items=[BatchFileItem(file_path=str(existing_pdf), copies=50)],
    )
    mgr.save_batch(updated)
    reloaded = mgr.load_all()
    assert len(reloaded) == 1
    assert reloaded[0].items[0].copies == 50

    # Delete batch
    assert mgr.delete_batch(saved.id) is True
    assert mgr.load_all() == []


def test_saved_batches_corrupt_json_recovery(tmp_path) -> None:
    batches_json = os.path.join(str(tmp_path), "batches.json")
    with open(batches_json, "w", encoding="utf-8") as fh:
        fh.write("{not valid json")

    mgr = BatchManager(batches_path=batches_json)
    assert mgr.load_all() == []
    assert os.path.isfile(batches_json + ".bak")


def test_auto_split_color_cover_routing_and_copy_splitting() -> None:
    """Multi-page PDF with split_color_cover sends page 1 to Color (simplex) and
    pages 2..end to B&W printers (duplex) with matching copies and collate=True."""
    job = PrintJob(
        file_path="/tmp/مذكرة الفيزياء.pdf",
        file_name="مذكرة الفيزياء.pdf",
        file_type="PDF",
        page_count=100,
        page_count_exact=True,
        copies=40,
        duplex=DUPLEX_LONG,
        color=COLOR_BW,
        assigned_printer=AUTO_PRINTER,
        split_color_cover=True,
        cover_pdf_path="/tmp/temp/cover_1.pdf",
        body_pdf_path="/tmp/temp/body_1.pdf",
    )

    plan = build_dispatch_plan(
        jobs=[job],
        selected_printers=["BW-1", "BW-2"],
        healthy_printers=["Color-1", "BW-1", "BW-2"],
        enable_page_balancing=True,
        enable_copy_splitting=True,
        color_printers=["Color-1"],
        bw_printers=["BW-1", "BW-2"],
    )

    assert not plan.skipped_jobs
    cover_tasks = [t for t in plan.tasks if t.task_role == TASK_ROLE_COVER]
    body_tasks = [t for t in plan.tasks if t.task_role == TASK_ROLE_BODY]

    assert len(cover_tasks) == 1
    assert cover_tasks[0].printer_name == "Color-1"
    assert cover_tasks[0].duplex == DUPLEX_SIMPLEX
    assert cover_tasks[0].color == COLOR_COLOR
    assert cover_tasks[0].copies == 40
    assert cover_tasks[0].page_count == 1
    assert cover_tasks[0].collate is True
    assert cover_tasks[0].pdf_path == "/tmp/temp/cover_1.pdf"

    assert len(body_tasks) == 2
    assert sum(t.copies for t in body_tasks) == 40
    assert sorted(t.printer_name for t in body_tasks) == ["BW-1", "BW-2"]
    for bt in body_tasks:
        assert bt.duplex == DUPLEX_LONG
        assert bt.color == COLOR_BW
        assert bt.page_count == 99
        assert bt.copies == 20
        assert bt.collate is True
        assert bt.pdf_path == "/tmp/temp/body_1.pdf"


def test_auto_split_color_cover_skips_when_no_healthy_color_printer() -> None:
    job = PrintJob(
        file_path="/tmp/notes.pdf",
        file_name="notes.pdf",
        file_type="PDF",
        page_count=50,
        page_count_exact=True,
        copies=10,
        split_color_cover=True,
    )
    plan = build_dispatch_plan(
        jobs=[job],
        selected_printers=["BW-1"],
        healthy_printers=["BW-1"],
        color_printers=["Color-Offline"],
        bw_printers=["BW-1"],
    )
    assert not plan.tasks
    assert job.job_id in plan.skipped_jobs
    assert "طابعة ألوان" in plan.skipped_jobs[job.job_id]


def test_split_pdf_cover_and_body_with_mocked_fitz(tmp_path, monkeypatch) -> None:
    src_pdf = tmp_path / "study_guide.pdf"
    src_pdf.write_bytes(b"%PDF-1.4 dummy")
    temp_dir = str(tmp_path / "temp")

    inserted_ranges: List[Tuple[int, int]] = []

    class _FakeDoc:
        def __init__(self, path: str = "") -> None:
            self.path = path
            self.needs_pass = False
            self.page_count = 12 if path else 0

        def insert_pdf(self, _src: Any, from_page: int, to_page: int) -> None:
            inserted_ranges.append((from_page, to_page))
            self.page_count = (to_page - from_page) + 1

        def save(self, out_path: str, **_kwargs: Any) -> None:
            with open(out_path, "wb") as fh:
                fh.write(b"%PDF-1.4 split")

        def close(self) -> None:
            pass

    class _FakeFitz:
        @staticmethod
        def open(path: str = "") -> _FakeDoc:
            return _FakeDoc(path)

    monkeypatch.setattr(converter_mod, "fitz", _FakeFitz)

    cover_path, body_path, body_pages = converter_mod.split_pdf_cover_and_body(
        str(src_pdf), temp_dir
    )
    assert os.path.isfile(cover_path)
    assert os.path.isfile(body_path)
    assert body_pages == 11
    assert inserted_ranges == [(0, 0), (1, 11)]


def test_optimize_pdf_for_fast_print_calls_deflate_garbage4(tmp_path, monkeypatch) -> None:
    src_pdf = tmp_path / "heavy.pdf"
    src_pdf.write_bytes(b"%PDF-1.4 " + (b"0" * 5000))
    temp_dir = str(tmp_path / "temp")

    save_calls: List[dict] = []

    class _FakePage:
        def get_images(self, full: bool = True) -> list:
            return []

        def replace_image(self, xref: int, stream: bytes) -> None:
            pass

    class _FakeDoc:
        def __init__(self, _path: str) -> None:
            self.needs_pass = False
            self.page_count = 3

        def load_page(self, _idx: int) -> _FakePage:
            return _FakePage()

        def save(self, out_path: str, **kwargs: Any) -> None:
            save_calls.append(kwargs)
            with open(out_path, "wb") as fh:
                fh.write(b"%PDF-1.4 compressed")

        def close(self) -> None:
            pass

    class _FakeFitz:
        @staticmethod
        def open(path: str) -> _FakeDoc:
            return _FakeDoc(path)

    monkeypatch.setattr(converter_mod, "fitz", _FakeFitz)

    out_pdf, orig_sz, opt_sz = converter_mod.optimize_pdf_for_fast_print(
        pdf_path=str(src_pdf),
        temp_dir=temp_dir,
        target_dpi=175,
        monochrome=True,
    )
    assert os.path.isfile(out_pdf)
    assert orig_sz > opt_sz
    assert len(save_calls) == 1
    assert save_calls[0]["deflate"] is True
    assert save_calls[0]["garbage"] == 4


def test_page_range_validation_and_arabic_normalization() -> None:
    from core.models import count_pages_in_range, validate_page_range

    assert validate_page_range("") == (True, "", "")
    assert validate_page_range("   ") == (True, "", "")
    assert validate_page_range("5") == (True, "5", "")
    assert validate_page_range("1-36") == (True, "1-36", "")
    assert validate_page_range("1 - 5 , 10 - 12") == (True, "1-5,10-12", "")
    # Arabic-Indic digits + Arabic comma normalization
    assert validate_page_range("١-٥، ١٠-١٢") == (True, "1-5,10-12", "")

    # Effective page counting
    assert count_pages_in_range("1-36", 100) == 36
    assert count_pages_in_range("1-5,10-12", 100) == 8
    assert count_pages_in_range("5", 100) == 1
    assert count_pages_in_range("", 100) == 100

    # Invalid ranges return Arabic errors
    for bad in ("abc", "1-5;rm", "0-5", "10-5", "1,,3", "1-", "-5", "1-2-3"):
        ok, _norm, err = validate_page_range(bad)
        assert ok is False
        assert len(err) > 0

    # Out-of-bounds against max_pages
    ok, _norm, err = validate_page_range("50-60", max_pages=30)
    assert ok is False
    assert "30" in err


def test_page_range_with_balancer_and_split_color_cover() -> None:
    from core.models import TASK_ROLE_FULL
    from core.printer_manager import build_sumatra_settings

    # 1. Normal job with page_range="1-36" on 200-page PDF balances by 36 pages
    normal_job = PrintJob(
        file_path="/tmp/book.pdf",
        file_name="book.pdf",
        file_type="PDF",
        page_count=200,
        page_count_exact=True,
        copies=10,
        duplex=DUPLEX_LONG,
        color=COLOR_BW,
        assigned_printer=AUTO_PRINTER,
        page_range="1-36",
    )
    plan_normal = build_dispatch_plan(
        jobs=[normal_job],
        selected_printers=["BW-1", "BW-2"],
        healthy_printers=["BW-1", "BW-2"],
        enable_copy_splitting=True,
    )
    assert not plan_normal.skipped_jobs
    assert len(plan_normal.tasks) == 2
    for t in plan_normal.tasks:
        assert t.task_role == TASK_ROLE_FULL
        assert t.page_range == "1-36"
        assert t.page_count == 36
        assert t.copies == 5
        settings = build_sumatra_settings(
            copies=t.copies, duplex=t.duplex, color=t.color, page_range=t.page_range
        )
        assert settings == "fit,duplexlong,monochrome,collate,5x,1-36"

    # 2. Split color cover with page_range="1-36": cover ignores page_range (""),
    #    body prints shifted "1-35" (original pages 2-36)!
    split_job = PrintJob(
        file_path="/tmp/notes.pdf",
        file_name="notes.pdf",
        file_type="PDF",
        page_count=100,
        page_count_exact=True,
        copies=20,
        assigned_printer=AUTO_PRINTER,
        split_color_cover=True,
        page_range="1-36",
        cover_pdf_path="/tmp/temp/cover.pdf",
        body_pdf_path="/tmp/temp/body.pdf",
    )
    plan_split = build_dispatch_plan(
        jobs=[split_job],
        selected_printers=["BW-1"],
        healthy_printers=["Color-1", "BW-1"],
        color_printers=["Color-1"],
        bw_printers=["BW-1"],
    )
    assert not plan_split.skipped_jobs
    cover_t = [t for t in plan_split.tasks if t.task_role == TASK_ROLE_COVER][0]
    body_t = [t for t in plan_split.tasks if t.task_role == TASK_ROLE_BODY][0]
    assert cover_t.page_range == ""
    assert cover_t.page_count == 1
    assert cover_t.copies == 20
    assert body_t.page_range == "1-35"
    assert body_t.page_count == 35
    assert body_t.copies == 20

    # 3. Split color cover with page_range="10-36" (excludes page 1):
    #    does NOT waste color cover; prints directly on B&W with "10-36"
    no_cover_job = PrintJob(
        file_path="/tmp/notes2.pdf",
        file_name="notes2.pdf",
        file_type="PDF",
        page_count=100,
        page_count_exact=True,
        copies=4,
        assigned_printer=AUTO_PRINTER,
        split_color_cover=True,
        page_range="10-36",
    )
    plan_no_cover = build_dispatch_plan(
        jobs=[no_cover_job],
        selected_printers=["BW-1"],
        healthy_printers=["Color-1", "BW-1"],
        color_printers=["Color-1"],
        bw_printers=["BW-1"],
    )
    assert len(plan_no_cover.tasks) == 1
    assert plan_no_cover.tasks[0].task_role == TASK_ROLE_FULL
    assert plan_no_cover.tasks[0].printer_name == "BW-1"
    assert plan_no_cover.tasks[0].page_range == "10-36"
    assert plan_no_cover.tasks[0].page_count == 27

    # 4. Invalid page_range is skipped with an Arabic error
    bad_job = PrintJob(
        file_path="/tmp/bad.pdf",
        file_name="bad.pdf",
        file_type="PDF",
        page_count=20,
        page_count_exact=True,
        page_range="invalid!!",
    )
    plan_bad = build_dispatch_plan(
        jobs=[bad_job],
        selected_printers=["BW-1"],
        healthy_printers=["BW-1"],
    )
    assert not plan_bad.tasks
    assert bad_job.job_id in plan_bad.skipped_jobs


def test_batches_json_persists_page_range(tmp_path) -> None:
    batches_json = os.path.join(str(tmp_path), "batches.json")
    mgr = BatchManager(batches_path=batches_json)

    pdf_file = tmp_path / "chap1.pdf"
    pdf_file.write_bytes(b"%PDF-1.4")

    job = PrintJob(
        file_path=str(pdf_file),
        file_name="chap1.pdf",
        file_type="PDF",
        page_count=80,
        copies=25,
        duplex=DUPLEX_LONG,
        color=COLOR_BW,
        split_color_cover=True,
        page_range="1-36",
    )
    batch = SavedBatch(
        name="باقة نطاق صفحات",
        items=[BatchFileItem.from_print_job(job)],
    )
    mgr.save_batch(batch)

    reloaded = mgr.load_all()
    assert len(reloaded) == 1
    assert reloaded[0].items[0].page_range == "1-36"
    assert reloaded[0].items[0].split_color_cover is True
    assert reloaded[0].items[0].copies == 25


def test_reset_job_if_done_and_requeue_jobs() -> None:
    from core.models import (
        STATUS_CANCELLED,
        STATUS_DONE,
        STATUS_ERROR,
        STATUS_WAITING,
        requeue_jobs,
        reset_job_if_done,
    )

    done_job = PrintJob(
        file_path="/tmp/a.pdf",
        file_name="a.pdf",
        file_type="PDF",
        status=STATUS_DONE,
        error_message="old note",
    )
    waiting_job = PrintJob(
        file_path="/tmp/b.pdf",
        file_name="b.pdf",
        file_type="PDF",
        status=STATUS_WAITING,
    )
    error_job = PrintJob(
        file_path="/tmp/c.pdf",
        file_name="c.pdf",
        file_type="PDF",
        status=STATUS_ERROR,
        error_message="paper out",
    )
    cancelled_job = PrintJob(
        file_path="/tmp/d.pdf",
        file_name="d.pdf",
        file_type="PDF",
        status=STATUS_CANCELLED,
    )

    # 1. Auto-reset on edit: only STATUS_DONE resets
    assert reset_job_if_done(waiting_job) is False
    assert reset_job_if_done(error_job) is False
    assert reset_job_if_done(done_job) is True
    assert done_job.status == STATUS_WAITING
    assert done_job.error_message == ""

    # 2. Selective requeue: resets ONLY selected jobs
    done_job.status = STATUS_DONE
    all_jobs = [done_job, waiting_job, error_job, cancelled_job]
    reset_selected = requeue_jobs(all_jobs, selected_job_ids=[done_job.job_id])
    assert [j.job_id for j in reset_selected] == [done_job.job_id]
    assert done_job.status == STATUS_WAITING
    assert error_job.status == STATUS_ERROR
    assert cancelled_job.status == STATUS_CANCELLED

    # 3. Unselected requeue: resets all DONE / CANCELLED / ERROR jobs
    done_job.status = STATUS_DONE
    reset_all = requeue_jobs(all_jobs, selected_job_ids=None)
    assert sorted(j.job_id for j in reset_all) == sorted(
        [done_job.job_id, error_job.job_id, cancelled_job.job_id]
    )
    for j in all_jobs:
        assert j.status == STATUS_WAITING
        assert j.error_message == ""


def test_printer_manager_allows_parallel_sumatra_execution(tmp_path, monkeypatch) -> None:
    """Confirm no global mutex blocks concurrent SumatraPDF printing across printers."""
    from concurrent.futures import ThreadPoolExecutor
    import threading
    import core.printer_manager as pm_mod
    from core.printer_manager import PrinterManager

    fake_sumatra = tmp_path / "SumatraPDF.exe"
    fake_sumatra.write_bytes(b"MZ")
    pdf_file = tmp_path / "parallel.pdf"
    pdf_file.write_bytes(b"%PDF-1.4")

    mgr = PrinterManager(sumatra_path=str(fake_sumatra))
    monkeypatch.setattr(mgr, "is_win32_available", lambda: False)

    barrier = threading.Barrier(2, timeout=3.0)

    class _Done:
        returncode = 0
        stdout = b""
        stderr = b""

    def _concurrent_run(cmd, **kwargs):
        # Both threads MUST reach the barrier concurrently; a global mutex would deadlock/timeout
        barrier.wait()
        return _Done()

    monkeypatch.setattr(pm_mod.subprocess, "run", _concurrent_run)

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(mgr.print_pdf, str(pdf_file), "Printer-1", 5, page_range="1-10")
        f2 = pool.submit(mgr.print_pdf, str(pdf_file), "Printer-2", 5, page_range="1-10")
        r1 = f1.result(timeout=5)
        r2 = f2.result(timeout=5)

    assert r1.success is True
    assert r2.success is True


def test_paper_size_sumatra_settings_and_auto_bin() -> None:
    from core.models import (
        PAPER_A3,
        PAPER_A4,
        PAPER_A5,
        PAPER_AUTO,
        PAPER_B5,
        PAPER_DEFAULT,
        normalize_paper_size,
    )
    from core.printer_manager import build_sumatra_settings

    # Normalization supports "", A4/B5/A5/A3, auto, and paper=auto
    assert normalize_paper_size("") == PAPER_DEFAULT
    assert normalize_paper_size("a4") == PAPER_A4
    assert normalize_paper_size("B5") == PAPER_B5
    assert normalize_paper_size("a5") == PAPER_A5
    assert normalize_paper_size("A3") == PAPER_A3
    assert normalize_paper_size("auto") == PAPER_AUTO
    assert normalize_paper_size("paper=auto") == PAPER_AUTO
    assert normalize_paper_size("paper=B5") == PAPER_B5

    # Driver default (empty paper_size) omits paper=
    assert build_sumatra_settings(copies=10, paper_size="") == (
        "fit,duplexlong,monochrome,collate,10x"
    )
    # Explicit paper size + collate enforced for copies > 1
    assert build_sumatra_settings(copies=20, paper_size="B5") == (
        "fit,duplexlong,monochrome,collate,20x,paper=B5"
    )
    # paper=auto + bin=auto + page_range + collate
    assert build_sumatra_settings(
        copies=5,
        duplex=DUPLEX_SIMPLEX,
        color=COLOR_COLOR,
        page_range="1-12",
        paper_size="paper=auto",
        auto_bin=True,
    ) == "fit,simplex,color,collate,5x,1-12,paper=auto,bin=auto"
    # Single copy with paper=A4 and bin=auto
    assert build_sumatra_settings(copies=1, paper_size="A4", auto_bin=True) == (
        "fit,duplexlong,monochrome,1x,paper=A4,bin=auto"
    )


def test_paper_size_persistence_in_config_presets_batches_and_balancer(tmp_path) -> None:
    from core.config import ConfigManager
    from core.models import PresetConfig

    # 1. Config & PresetConfig round-trip with paper_size + auto_tray_bin
    cfg_path = os.path.join(str(tmp_path), "config.json")
    cfg_mgr = ConfigManager(config_path=cfg_path)
    cfg = cfg_mgr.load()
    cfg.auto_tray_bin = True
    cfg.presets.append(
        PresetConfig(
            id="preset_b5_notes",
            name="مذكرة B5",
            duplex=DUPLEX_LONG,
            color=COLOR_BW,
            paper_size="B5",
        )
    )
    cfg_mgr.save(cfg)

    reloaded_cfg = cfg_mgr.load()
    assert reloaded_cfg.auto_tray_bin is True
    b5_preset = [p for p in reloaded_cfg.presets if p.id == "preset_b5_notes"][0]
    assert b5_preset.paper_size == "B5"

    # 2. batches.json round-trip with paper_size
    batches_path = os.path.join(str(tmp_path), "batches.json")
    bmgr = BatchManager(batches_path=batches_path)
    pdf_file = tmp_path / "b5_book.pdf"
    pdf_file.write_bytes(b"%PDF-1.4")

    job = PrintJob(
        file_path=str(pdf_file),
        file_name="b5_book.pdf",
        file_type="PDF",
        page_count=40,
        page_count_exact=True,
        copies=10,
        duplex=DUPLEX_LONG,
        color=COLOR_BW,
        split_color_cover=True,
        page_range="1-20",
        paper_size="B5",
    )
    bmgr.save_batch(SavedBatch(name="باقة B5", items=[BatchFileItem.from_print_job(job)]))
    reloaded_batches = bmgr.load_all()
    assert reloaded_batches[0].items[0].paper_size == "B5"

    # 3. Balancer propagates paper_size and auto_bin to both cover & body tasks
    plan = build_dispatch_plan(
        jobs=[job],
        selected_printers=["BW-1"],
        healthy_printers=["Color-1", "BW-1"],
        color_printers=["Color-1"],
        bw_printers=["BW-1"],
        auto_bin=True,
    )
    assert not plan.skipped_jobs
    assert len(plan.tasks) == 2
    for task in plan.tasks:
        assert task.paper_size == "B5"
        assert task.auto_bin is True
        assert task.collate is True


def test_create_2up_pdf_rtl_ltr_dimensions_and_page_range(tmp_path, monkeypatch) -> None:
    import types
    import core.converter as conv_mod
    from core.converter import create_2up_pdf, get_landscape_paper_size_pt

    # 1. Verify landscape dimensions in PDF points
    assert get_landscape_paper_size_pt("A4") == (842.0, 595.0)
    assert get_landscape_paper_size_pt("B5") == (728.5, 516.0)
    assert get_landscape_paper_size_pt("A5") == (595.0, 420.0)
    assert get_landscape_paper_size_pt("A3") == (1191.0, 842.0)
    assert get_landscape_paper_size_pt("") == (842.0, 595.0)
    assert get_landscape_paper_size_pt("auto") == (842.0, 595.0)

    # 2. Build a lightweight mock fitz module to verify exact Rect placement & page count
    created_docs = []

    class _FakeRect:
        def __init__(self, x0, y0, x1, y1):
            self.x0 = float(x0)
            self.y0 = float(y0)
            self.x1 = float(x1)
            self.y1 = float(y1)

    class _FakeOutPage:
        def __init__(self, width, height):
            self.width = float(width)
            self.height = float(height)
            self.placements = []

        def show_pdf_page(self, rect, src_doc, pno, keep_proportion=True):
            self.placements.append((rect, int(pno), bool(keep_proportion)))

    class _FakeDoc:
        def __init__(self, path=None, page_count=0):
            self.path = path
            self.needs_pass = False
            self._pages = []
            self._src_page_count = page_count
            self.saved_kwargs = None

        @property
        def page_count(self):
            return self._src_page_count if self.path is not None else len(self._pages)

        def new_page(self, width=842.0, height=595.0):
            page = _FakeOutPage(width, height)
            self._pages.append(page)
            return page

        def save(self, out_path, **kwargs):
            self.saved_kwargs = kwargs
            with open(out_path, "wb") as fh:
                fh.write(b"%PDF-1.4\n%2up-mock\n")

        def close(self):
            pass

    def _fake_open(path=None):
        if path is None:
            doc = _FakeDoc(path=None)
            created_docs.append(doc)
            return doc
        return _FakeDoc(path=path, page_count=10)

    fake_fitz = types.SimpleNamespace(Rect=_FakeRect, open=_fake_open)
    monkeypatch.setattr(conv_mod, "fitz", fake_fitz)

    src_pdf = tmp_path / "book_10p.pdf"
    src_pdf.write_bytes(b"%PDF-1.4")

    # 2a. RTL with page_range="1-5" on a 10-page PDF -> 3 sheets (ceil(5/2)) on B5 landscape
    out_rtl = tmp_path / "out_rtl_b5.pdf"
    sheets_rtl = create_2up_pdf(
        input_pdf=str(src_pdf),
        output_pdf=str(out_rtl),
        target_paper="B5",
        rtl=True,
        page_range="1-5",
    )
    assert sheets_rtl == 3
    assert out_rtl.is_file()
    rtl_doc = created_docs[-1]
    assert len(rtl_doc._pages) == 3
    # Verify B5 landscape dimensions (728.5 x 516.0)
    assert rtl_doc._pages[0].width == 728.5
    assert rtl_doc._pages[0].height == 516.0
    # Sheet 1: source page 0 (page 1) on RIGHT, source page 1 (page 2) on LEFT
    p0_first_rect, p0_first_pno, p0_first_kp = rtl_doc._pages[0].placements[0]
    p0_second_rect, p0_second_pno, p0_second_kp = rtl_doc._pages[0].placements[1]
    assert p0_first_pno == 0 and p0_second_pno == 1
    assert p0_first_kp is True and p0_second_kp is True
    assert p0_first_rect.x0 > p0_second_rect.x0  # RTL: first page is on the right half
    # Sheet 2: source pages 2, 3
    assert [p[1] for p in rtl_doc._pages[1].placements] == [2, 3]
    # Sheet 3 (odd last page): only source page 4 placed on the RIGHT half
    assert len(rtl_doc._pages[2].placements) == 1
    assert rtl_doc._pages[2].placements[0][1] == 4
    assert rtl_doc._pages[2].placements[0][0].x0 == p0_first_rect.x0
    assert rtl_doc.saved_kwargs == {"garbage": 4, "deflate": True}

    # 2b. LTR on A4 landscape -> first page on LEFT, second page on RIGHT
    out_ltr = tmp_path / "out_ltr_a4.pdf"
    sheets_ltr = create_2up_pdf(
        input_pdf=str(src_pdf),
        output_pdf=str(out_ltr),
        target_paper="A4",
        rtl=False,
        page_range="1-4",
    )
    assert sheets_ltr == 2
    ltr_doc = created_docs[-1]
    assert ltr_doc._pages[0].width == 842.0
    assert ltr_doc._pages[0].height == 595.0
    ltr_first_rect, ltr_first_pno, _ = ltr_doc._pages[0].placements[0]
    ltr_second_rect, ltr_second_pno, _ = ltr_doc._pages[0].placements[1]
    assert ltr_first_pno == 0 and ltr_second_pno == 1
    assert ltr_first_rect.x0 < ltr_second_rect.x0  # LTR: first page is on the left half


def test_2up_load_balancing_config_presets_and_batches(tmp_path) -> None:
    from core.config import ConfigManager
    from core.models import (
        PAGES_PER_SHEET_1,
        PAGES_PER_SHEET_2,
        PresetConfig,
        STATUS_DONE,
        STATUS_WAITING,
        normalize_pages_per_sheet,
        reset_job_if_done,
    )

    # 1. Normalization & effective_page_count (ceil(pages / 2))
    assert normalize_pages_per_sheet(1) == PAGES_PER_SHEET_1
    assert normalize_pages_per_sheet(2) == PAGES_PER_SHEET_2
    assert normalize_pages_per_sheet("2") == PAGES_PER_SHEET_2
    assert normalize_pages_per_sheet(99) == PAGES_PER_SHEET_1

    pdf_file = tmp_path / "notes_101p.pdf"
    pdf_file.write_bytes(b"%PDF-1.4")

    job_normal = PrintJob(
        file_path=str(pdf_file),
        file_name="notes_101p.pdf",
        file_type="PDF",
        page_count=101,
        page_count_exact=True,
        copies=2,
        pages_per_sheet=PAGES_PER_SHEET_1,
    )
    assert job_normal.effective_page_count == 101

    job_2up = PrintJob(
        file_path=str(pdf_file),
        file_name="notes_101p.pdf",
        file_type="PDF",
        page_count=101,
        page_count_exact=True,
        copies=2,
        pages_per_sheet=PAGES_PER_SHEET_2,
        n_up_rtl=True,
    )
    assert job_2up.effective_page_count == 51  # ceil(101 / 2)

    job_2up_range = PrintJob(
        file_path=str(pdf_file),
        file_name="notes_101p.pdf",
        file_type="PDF",
        page_count=101,
        page_count_exact=True,
        copies=4,
        page_range="1-35",
        pages_per_sheet=PAGES_PER_SHEET_2,
        range_baked_in_pdf=True,
        status=STATUS_DONE,
    )
    assert job_2up_range.effective_page_count == 18  # ceil(35 / 2)

    # Auto-reset STATUS_DONE when editing pages_per_sheet
    assert reset_job_if_done(job_2up_range) is True
    assert job_2up_range.status == STATUS_WAITING

    # 2. Balancer uses ceil(pages / 2) & clears task.page_range when range_baked_in_pdf=True
    plan = build_dispatch_plan(
        jobs=[job_2up_range],
        selected_printers=["BW-1", "BW-2"],
        healthy_printers=["BW-1", "BW-2"],
        enable_page_balancing=True,
        enable_copy_splitting=True,
    )
    assert not plan.skipped_jobs
    assert len(plan.tasks) == 2
    for t in plan.tasks:
        assert t.page_count == 18
        assert t.copies == 2
        assert t.total_pages == 36
        assert t.page_range == ""  # baked into 2-up temp PDF, not re-sliced by SumatraPDF

    # 3. Split-cover + 2-Up: cover stays 1 sheet (color simplex), body is ceil((41-1)/2) = 20 sheets
    job_split_2up = PrintJob(
        file_path=str(pdf_file),
        file_name="cover_and_body.pdf",
        file_type="PDF",
        page_count=41,
        page_count_exact=True,
        copies=5,
        split_color_cover=True,
        pages_per_sheet=PAGES_PER_SHEET_2,
        range_baked_in_pdf=True,
    )
    split_plan = build_dispatch_plan(
        jobs=[job_split_2up],
        selected_printers=["BW-1"],
        healthy_printers=["Color-1", "BW-1"],
        color_printers=["Color-1"],
        bw_printers=["BW-1"],
    )
    assert not split_plan.skipped_jobs
    assert len(split_plan.tasks) == 2
    cover_task = [t for t in split_plan.tasks if t.printer_name == "Color-1"][0]
    body_task = [t for t in split_plan.tasks if t.printer_name == "BW-1"][0]
    assert cover_task.page_count == 1
    assert cover_task.duplex == DUPLEX_SIMPLEX
    assert body_task.page_count == 20  # ceil(40 / 2)
    assert body_task.page_range == ""

    # 4. Config, PresetConfig, and batches.json round-trip for pages_per_sheet & n_up_rtl
    cfg_path = os.path.join(str(tmp_path), "config.json")
    cfg_mgr = ConfigManager(config_path=cfg_path)
    cfg = cfg_mgr.load()
    cfg.n_up_rtl = False
    cfg.presets.append(
        PresetConfig(
            id="preset_2up_summary",
            name="ملخص 2 في 1",
            duplex=DUPLEX_LONG,
            color=COLOR_BW,
            paper_size="A4",
            pages_per_sheet=PAGES_PER_SHEET_2,
        )
    )
    cfg_mgr.save(cfg)
    reloaded_cfg = cfg_mgr.load()
    assert reloaded_cfg.n_up_rtl is False
    p2up = [p for p in reloaded_cfg.presets if p.id == "preset_2up_summary"][0]
    assert p2up.pages_per_sheet == PAGES_PER_SHEET_2

    batches_path = os.path.join(str(tmp_path), "batches.json")
    bmgr = BatchManager(batches_path=batches_path)
    job_2up.n_up_rtl = False
    bmgr.save_batch(SavedBatch(name="باقة 2 في 1", items=[BatchFileItem.from_print_job(job_2up)]))
    reloaded_batches = bmgr.load_all()
    assert reloaded_batches[0].items[0].pages_per_sheet == PAGES_PER_SHEET_2
    assert reloaded_batches[0].items[0].n_up_rtl is False




