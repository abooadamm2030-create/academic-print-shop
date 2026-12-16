# -*- coding: utf-8 -*-
"""Tests for smart multi-printer load balancing algorithms."""
from __future__ import annotations

from core.balancer import balance_jobs_by_pages, build_dispatch_plan, split_copies
from core.models import AUTO_PRINTER, COLOR_BW, DUPLEX_LONG, PrintJob


def _make_job(name: str, pages: int, copies: int = 1, printer: str = AUTO_PRINTER) -> PrintJob:
    return PrintJob(
        file_path="/tmp/{0}".format(name),
        file_name=name,
        file_type="PDF",
        page_count=pages,
        page_count_exact=True,
        copies=copies,
        duplex=DUPLEX_LONG,
        color=COLOR_BW,
        assigned_printer=printer,
    )


def test_split_copies_even_two_printers() -> None:
    splits = split_copies(100, ["HP-Laser-1", "HP-Laser-2"])
    assert splits == [("HP-Laser-1", 50), ("HP-Laser-2", 50)]


def test_split_copies_remainder_three_printers() -> None:
    splits = split_copies(10, ["P1", "P2", "P3"])
    assert splits == [("P1", 4), ("P2", 3), ("P3", 3)]
    assert sum(c for _, c in splits) == 10


def test_split_copies_remainder_respects_initial_loads() -> None:
    splits = split_copies(5, ["P1", "P2"], initial_loads={"P1": 200, "P2": 50})
    # P2 has lower load so it gets the extra copy (3 vs 2)
    assert dict(splits) == {"P2": 3, "P1": 2}


def test_page_balanced_distribution_200_vs_ten_10_pages() -> None:
    """Exact spec scenario: one 200-page file + ten 10-page files across 2 printers."""
    jobs = [_make_job("big_book.pdf", 200)] + [
        _make_job("sheet_{0}.pdf".format(i), 10) for i in range(10)
    ]
    assignments, loads = balance_jobs_by_pages(jobs, ["Printer-A", "Printer-B"])

    assert loads["Printer-A"] == 200
    assert loads["Printer-B"] == 100
    assert len(assignments["Printer-A"]) == 1
    assert len(assignments["Printer-B"]) == 10


def test_build_dispatch_plan_splits_multi_copy_and_balances_single_copy() -> None:
    jobs = [
        _make_job("ملخص_1.pdf", pages=20, copies=100),  # split 50 + 50
        _make_job("مذكرة_كبيرة.pdf", pages=120, copies=1),
        _make_job("امتحان_1.pdf", pages=60, copies=1),
        _make_job("امتحان_2.pdf", pages=60, copies=1),
    ]
    plan = build_dispatch_plan(
        jobs=jobs,
        selected_printers=["HP-1", "HP-2"],
        healthy_printers=["HP-1", "HP-2"],
        enable_page_balancing=True,
        enable_copy_splitting=True,
    )

    assert not plan.skipped_jobs
    # Single-copy jobs balanced: HP-1 gets 120p, HP-2 gets 60+60=120p
    # Split job: 50*20=1000p on HP-1 + 50*20=1000p on HP-2
    assert plan.printer_loads["HP-1"] == 1120
    assert plan.printer_loads["HP-2"] == 1120


def test_build_dispatch_plan_blocks_unhealthy_printers() -> None:
    job_pinned_bad = _make_job("cover.pdf", pages=2, copies=1, printer="Color-Offline")
    job_auto = _make_job("notes.pdf", pages=50, copies=10, printer=AUTO_PRINTER)

    plan = build_dispatch_plan(
        jobs=[job_pinned_bad, job_auto],
        selected_printers=["BW-Online", "BW-Offline"],
        healthy_printers=["BW-Online"],
        enable_page_balancing=True,
        enable_copy_splitting=True,
    )

    assert job_pinned_bad.job_id in plan.skipped_jobs
    assert len(plan.tasks) == 1
    assert plan.tasks[0].printer_name == "BW-Online"
    assert plan.tasks[0].copies == 10
