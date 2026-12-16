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
