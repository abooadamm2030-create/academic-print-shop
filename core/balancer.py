# -*- coding: utf-8 -*-
"""Smart multi-printer load balancing algorithms (Python 3.8+ compatible).

Provides:
1. Page-Balanced Distribution (Greedy Longest Processing Time / LPT by total pages).
2. Copy Splitting (even splitting of N copies across K selected printers).
3. Combined dispatch plan generation respecting pinned printers and health checks.
"""
from __future__ import annotations

from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from core.models import (
    AUTO_PRINTER,
    COLOR_BW,
    COLOR_COLOR,
    DUPLEX_LONG,
    DUPLEX_SIMPLEX,
    DispatchPlan,
    DispatchTask,
    PAGES_PER_SHEET_2,
    PrintJob,
    TASK_ROLE_BODY,
    TASK_ROLE_COVER,
    TASK_ROLE_FULL,
    normalize_pages_per_sheet,
    normalize_paper_size,
    shift_page_range_for_body,
    validate_page_range,
)


def split_copies(
    total_copies: int,
    printers: Sequence[str],
    initial_loads: Optional[Dict[str, int]] = None,
) -> List[Tuple[str, int]]:
    """Split N copies evenly across K printers.

    Example:
        split_copies(100, ["P1", "P2"]) -> [("P1", 50), ("P2", 50)]
        split_copies(10, ["P1", "P2", "P3"]) -> [("P1", 4), ("P2", 3), ("P3", 3)]
        split_copies(1, ["P1", "P2"]) -> [("P1", 1)]  (least-loaded printer if initial_loads given)

    When N is not evenly divisible by K, remainder copies are assigned to the
    least-loaded printers first (preserving original order on ties).
    """
    unique_printers: List[str] = []
    for p in printers:
        if p and p not in unique_printers:
            unique_printers.append(p)

    if total_copies <= 0 or not unique_printers:
        return []

    k = len(unique_printers)
    if k == 1:
        return [(unique_printers[0], int(total_copies))]

    base_copies, remainder = divmod(int(total_copies), k)

    # Sort printers by current load ascending (stable sort preserves user order on ties)
    loads = initial_loads or {}
    ordered_printers = sorted(
        unique_printers,
        key=lambda name: loads.get(name, 0),
    )

    allocations: List[Tuple[str, int]] = []
    for idx, printer_name in enumerate(ordered_printers):
        count = base_copies + (1 if idx < remainder else 0)
        if count > 0:
            allocations.append((printer_name, count))

    return allocations


def balance_jobs_by_pages(
    jobs: Sequence[PrintJob],
    printers: Sequence[str],
    initial_loads: Optional[Dict[str, int]] = None,
) -> Tuple[Dict[str, List[PrintJob]], Dict[str, int]]:
    """Distribute whole jobs across printers using Greedy LPT by total page count.

    Jobs are sorted descending by ``job.total_pages`` (effective_pages * copies),
    and each job is assigned to the printer with the minimum accumulated page load.
    """
    unique_printers: List[str] = []
    for p in printers:
        if p and p not in unique_printers:
            unique_printers.append(p)

    if not unique_printers:
        return {}, {}

    loads: Dict[str, int] = {
        p: max(0, int((initial_loads or {}).get(p, 0)))
        for p in unique_printers
    }
    assignments: Dict[str, List[PrintJob]] = {p: [] for p in unique_printers}

    # Longest Processing Time first (descending by total pages)
    sorted_jobs = sorted(jobs, key=lambda j: j.total_pages, reverse=True)

    for job in sorted_jobs:
        # Pick printer with smallest current page load (tie-break by printer list order)
        target_printer = min(unique_printers, key=lambda p: loads[p])
        assignments[target_printer].append(job)
        loads[target_printer] += job.total_pages

    return assignments, loads


def _filter_printers(
    printers: Optional[Sequence[str]],
    healthy_set: Optional[set],
) -> List[str]:
    result: List[str] = []
    if not printers:
        return result
    for p in printers:
        if not p or p in result:
            continue
        if healthy_set is not None and p not in healthy_set:
            continue
        result.append(p)
    return result


def build_dispatch_plan(
    jobs: Sequence[PrintJob],
    selected_printers: Sequence[str],
    healthy_printers: Optional[Iterable[str]] = None,
    enable_page_balancing: bool = True,
    enable_copy_splitting: bool = True,
    initial_loads: Optional[Dict[str, int]] = None,
    color_printers: Optional[Sequence[str]] = None,
    bw_printers: Optional[Sequence[str]] = None,
    auto_bin: bool = False,
) -> DispatchPlan:
    """Create a full multi-printer dispatch plan for queued jobs.

    Rules:
    1. Validates ``job.page_range`` (records clear Arabic error in ``skipped_jobs`` if invalid).
    2. If ``healthy_printers`` is provided, unhealthy printers are excluded and any
       job explicitly pinned to an unhealthy printer is recorded in ``skipped_jobs``.
    3. Jobs with ``split_color_cover=True`` and ``page_count >= 2``:
       - If ``page_range`` includes page 1 (or is empty):
         * Cover task (page 1): routed to healthy ``color_printers`` with ``simplex`` + ``color``
           and ``page_range=""`` (custom range is ignored on the 1-page cover PDF).
         * Body task (pages 2..end): routed to healthy ``bw_printers`` (or ``selected_printers``
           fallback) with ``duplexlong`` + ``monochrome`` and shifted body ``page_range``.
       - If ``page_range`` excludes page 1 (e.g. ``10-36``): cover split is skipped and the
         job prints directly with its ``page_range`` on the selected printer(s).
    4. Propagates ``paper_size`` and ``auto_bin`` to all generated ``DispatchTask`` items.
    """
    plan = DispatchPlan()

    healthy_set = set(healthy_printers) if healthy_printers is not None else None
    active_printers = _filter_printers(selected_printers, healthy_set)
    active_color_printers = _filter_printers(color_printers, healthy_set)
    active_bw_printers = _filter_printers(bw_printers, healthy_set) or list(active_printers)

    # Track accumulated page load and task count per printer
    loads: Dict[str, int] = {
        p: max(0, int((initial_loads or {}).get(p, 0)))
        for p in active_printers
    }
    job_counts: Dict[str, int] = {p: 0 for p in active_printers}

    def _ensure_printer_tracked(pname: str) -> None:
        if pname not in loads:
            loads[pname] = max(0, int((initial_loads or {}).get(pname, 0)))
            job_counts[pname] = 0

    def _add_task(task: DispatchTask) -> None:
        _ensure_printer_tracked(task.printer_name)
        plan.tasks.append(task)
        loads[task.printer_name] += task.total_pages
        job_counts[task.printer_name] += 1

    auto_single_or_whole_jobs: List[Tuple[PrintJob, str]] = []
    auto_split_jobs: List[Tuple[PrintJob, str]] = []
    # (job, target_bw_list, body_pages, shifted_body_range)
    cover_split_body_queue: List[Tuple[PrintJob, List[str], int, str]] = []

    # Step 1: Validate page_range, handle auto-split color cover & pinned normal jobs
    for job in jobs:
        copies = max(1, int(job.copies))
        norm_paper = normalize_paper_size(job.paper_size)
        is_2up = normalize_pages_per_sheet(job.pages_per_sheet) == PAGES_PER_SHEET_2
        max_p = job.page_count if (job.page_count > 0 and job.page_count_exact) else None
        is_valid_range, norm_range, range_err = validate_page_range(
            job.page_range, max_pages=max_p
        )
        if not is_valid_range:
            plan.skipped_jobs[job.job_id] = range_err
            continue

        # When 2-Up imposition already filtered source pages into a temp PDF,
        # SumatraPDF must print all pages of that temp PDF (do not re-apply page_range).
        effective_task_range = "" if job.range_baked_in_pdf else norm_range

        # 1A. Auto-split Color Cover (page 1 -> Color simplex, pages 2..end -> B&W duplex)
        if job.split_color_cover and job.page_count >= 2:
            includes_p1, shifted_body_range, body_pages = shift_page_range_for_body(
                norm_range, job.page_count
            )
            if includes_p1:
                if not active_color_printers:
                    plan.skipped_jobs[job.job_id] = (
                        "لا توجد طابعة ألوان جاهزة ومحددة في الإعدادات لفصل الغلاف (صفحة 1)"
                    )
                    continue

                body_sheet_pages = (
                    (body_pages + 1) // 2 if (is_2up and body_pages > 0) else body_pages
                )
                effective_body_range = "" if job.range_baked_in_pdf else shifted_body_range

                target_bw_list: List[str] = []
                if body_sheet_pages > 0:
                    if job.assigned_printer and job.assigned_printer != AUTO_PRINTER:
                        if healthy_set is not None and job.assigned_printer not in healthy_set:
                            plan.skipped_jobs[job.job_id] = (
                                "الطابعة المخصصة ({0}) غير متصلة أو بها خطأ".format(
                                    job.assigned_printer
                                )
                            )
                            continue
                        target_bw_list = [job.assigned_printer]
                    else:
                        target_bw_list = list(active_bw_printers)

                    if not target_bw_list:
                        plan.skipped_jobs[job.job_id] = (
                            "لا توجد طابعة أبيض وأسود جاهزة لطباعة الصفحات الداخلية (من صفحة 2)"
                        )
                        continue

                # Schedule Cover (page 1) -> Color printer(s), simplex, color, page_range=""
                cover_path = job.cover_pdf_path or job.effective_pdf_path
                if enable_copy_splitting and len(active_color_printers) >= 2 and copies >= 2:
                    for p in active_color_printers:
                        _ensure_printer_tracked(p)
                    cover_splits = split_copies(copies, active_color_printers, initial_loads=loads)
                    for idx, (c_printer, c_copies) in enumerate(cover_splits, start=1):
                        _add_task(
                            DispatchTask(
                                job_id=job.job_id,
                                file_name=job.file_name,
                                pdf_path=cover_path,
                                printer_name=c_printer,
                                copies=c_copies,
                                duplex=DUPLEX_SIMPLEX,
                                color=COLOR_COLOR,
                                scaling=job.scaling,
                                page_count=1,
                                part_index=idx,
                                total_parts=len(cover_splits),
                                task_role=TASK_ROLE_COVER,
                                collate=True,
                                page_range="",
                                paper_size=norm_paper,
                                auto_bin=bool(auto_bin),
                            )
                        )
                else:
                    for p in active_color_printers:
                        _ensure_printer_tracked(p)
                    chosen_color = min(active_color_printers, key=lambda p: loads[p])
                    _add_task(
                        DispatchTask(
                            job_id=job.job_id,
                            file_name=job.file_name,
                            pdf_path=cover_path,
                            printer_name=chosen_color,
                            copies=copies,
                            duplex=DUPLEX_SIMPLEX,
                            color=COLOR_COLOR,
                            scaling=job.scaling,
                            page_count=1,
                            part_index=1,
                            total_parts=1,
                            task_role=TASK_ROLE_COVER,
                            collate=True,
                            page_range="",
                            paper_size=norm_paper,
                            auto_bin=bool(auto_bin),
                        )
                    )

                if body_sheet_pages > 0:
                    cover_split_body_queue.append(
                        (job, target_bw_list, body_sheet_pages, effective_body_range)
                    )
                continue

        # 1B. Normal job pinned to a specific printer
        pinned = job.assigned_printer
        if pinned and pinned != AUTO_PRINTER:
            if healthy_set is not None and pinned not in healthy_set:
                plan.skipped_jobs[job.job_id] = (
                    "الطابعة المخصصة ({0}) غير متصلة أو بها خطأ".format(pinned)
                )
                continue

            _add_task(
                DispatchTask(
                    job_id=job.job_id,
                    file_name=job.file_name,
                    pdf_path=job.effective_pdf_path,
                    printer_name=pinned,
                    copies=copies,
                    duplex=job.duplex,
                    color=job.color,
                    scaling=job.scaling,
                    page_count=job.effective_page_count,
                    part_index=1,
                    total_parts=1,
                    task_role=TASK_ROLE_FULL,
                    collate=True,
                    page_range=effective_task_range,
                    paper_size=norm_paper,
                    auto_bin=bool(auto_bin),
                )
            )
        else:
            if not active_printers:
                plan.skipped_jobs[job.job_id] = (
                    "لا توجد طابعة جاهزة ومتصلة مختارة لتنفيذ الطباعة"
                )
                continue

            if enable_copy_splitting and len(active_printers) >= 2 and copies >= 2:
                auto_split_jobs.append((job, effective_task_range))
            else:
                auto_single_or_whole_jobs.append((job, effective_task_range))

    # Step 2: Balance whole/single-copy auto jobs across active printers
    if auto_single_or_whole_jobs and active_printers:
        if len(active_printers) == 1:
            only_printer = active_printers[0]
            for job, norm_range in auto_single_or_whole_jobs:
                _add_task(
                    DispatchTask(
                        job_id=job.job_id,
                        file_name=job.file_name,
                        pdf_path=job.effective_pdf_path,
                        printer_name=only_printer,
                        copies=max(1, int(job.copies)),
                        duplex=job.duplex,
                        color=job.color,
                        scaling=job.scaling,
                        page_count=job.effective_page_count,
                        part_index=1,
                        total_parts=1,
                        task_role=TASK_ROLE_FULL,
                        collate=True,
                        page_range=norm_range,
                        paper_size=normalize_paper_size(job.paper_size),
                        auto_bin=bool(auto_bin),
                    )
                )
        elif enable_page_balancing:
            sorted_jobs = sorted(
                auto_single_or_whole_jobs,
                key=lambda item: item[0].total_pages,
                reverse=True,
            )
            for job, norm_range in sorted_jobs:
                target = min(active_printers, key=lambda p: loads[p])
                _add_task(
                    DispatchTask(
                        job_id=job.job_id,
                        file_name=job.file_name,
                        pdf_path=job.effective_pdf_path,
                        printer_name=target,
                        copies=max(1, int(job.copies)),
                        duplex=job.duplex,
                        color=job.color,
                        scaling=job.scaling,
                        page_count=job.effective_page_count,
                        part_index=1,
                        total_parts=1,
                        task_role=TASK_ROLE_FULL,
                        collate=True,
                        page_range=norm_range,
                        paper_size=normalize_paper_size(job.paper_size),
                        auto_bin=bool(auto_bin),
                    )
                )
        else:
            for idx, (job, norm_range) in enumerate(auto_single_or_whole_jobs):
                target = active_printers[idx % len(active_printers)]
                _add_task(
                    DispatchTask(
                        job_id=job.job_id,
                        file_name=job.file_name,
                        pdf_path=job.effective_pdf_path,
                        printer_name=target,
                        copies=max(1, int(job.copies)),
                        duplex=job.duplex,
                        color=job.color,
                        scaling=job.scaling,
                        page_count=job.effective_page_count,
                        part_index=1,
                        total_parts=1,
                        task_role=TASK_ROLE_FULL,
                        collate=True,
                        page_range=norm_range,
                        paper_size=normalize_paper_size(job.paper_size),
                        auto_bin=bool(auto_bin),
                    )
                )

    # Step 3: Split multi-copy auto jobs evenly across active printers
    if auto_split_jobs and active_printers:
        sorted_split = sorted(
            auto_split_jobs,
            key=lambda item: item[0].total_pages,
            reverse=True,
        )
        for job, norm_range in sorted_split:
            splits = split_copies(
                total_copies=int(job.copies),
                printers=active_printers,
                initial_loads=loads,
            )
            total_parts = len(splits)
            eff_pages = job.effective_page_count
            norm_paper = normalize_paper_size(job.paper_size)
            for part_idx, (printer_name, part_copies) in enumerate(splits, start=1):
                _add_task(
                    DispatchTask(
                        job_id=job.job_id,
                        file_name=job.file_name,
                        pdf_path=job.effective_pdf_path,
                        printer_name=printer_name,
                        copies=part_copies,
                        duplex=job.duplex,
                        color=job.color,
                        scaling=job.scaling,
                        page_count=eff_pages,
                        part_index=part_idx,
                        total_parts=total_parts,
                        task_role=TASK_ROLE_FULL,
                        collate=True,
                        page_range=norm_range,
                        paper_size=norm_paper,
                        auto_bin=bool(auto_bin),
                    )
                )

    # Step 4: Dispatch B&W Body tasks (pages 2..end) of auto-split cover jobs
    if cover_split_body_queue:
        cover_split_body_queue.sort(
            key=lambda entry: entry[2] * max(1, int(entry[0].copies)),
            reverse=True,
        )
        for job, target_bw_list, body_pages, shifted_body_range in cover_split_body_queue:
            for p in target_bw_list:
                _ensure_printer_tracked(p)
            copies = max(1, int(job.copies))
            body_path = job.body_pdf_path or job.effective_pdf_path
            norm_paper = normalize_paper_size(job.paper_size)

            if enable_copy_splitting and len(target_bw_list) >= 2 and copies >= 2:
                splits = split_copies(copies, target_bw_list, initial_loads=loads)
                for part_idx, (bw_printer, part_copies) in enumerate(splits, start=1):
                    _add_task(
                        DispatchTask(
                            job_id=job.job_id,
                            file_name=job.file_name,
                            pdf_path=body_path,
                            printer_name=bw_printer,
                            copies=part_copies,
                            duplex=DUPLEX_LONG,
                            color=COLOR_BW,
                            scaling=job.scaling,
                            page_count=body_pages,
                            part_index=part_idx,
                            total_parts=len(splits),
                            task_role=TASK_ROLE_BODY,
                            collate=True,
                            page_range=shifted_body_range,
                            paper_size=norm_paper,
                            auto_bin=bool(auto_bin),
                        )
                    )
            else:
                chosen_bw = (
                    min(target_bw_list, key=lambda p: loads[p])
                    if enable_page_balancing
                    else target_bw_list[0]
                )
                _add_task(
                    DispatchTask(
                        job_id=job.job_id,
                        file_name=job.file_name,
                        pdf_path=body_path,
                        printer_name=chosen_bw,
                        copies=copies,
                        duplex=DUPLEX_LONG,
                        color=COLOR_BW,
                        scaling=job.scaling,
                        page_count=body_pages,
                        part_index=1,
                        total_parts=1,
                        task_role=TASK_ROLE_BODY,
                        collate=True,
                        page_range=shifted_body_range,
                        paper_size=norm_paper,
                        auto_bin=bool(auto_bin),
                    )
                )

    plan.printer_loads = loads
    plan.printer_job_counts = job_counts
    return plan
