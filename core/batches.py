# -*- coding: utf-8 -*-
"""Saved Batches management (batches.json) - Python 3.8.10 / Windows 7 compatible.

Persists named academic study-guide batches (e.g., "مذكرات فرقة أولى") with
file paths, per-file copies, duplex, color, preset, and cover-split settings.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import datetime
import json
import os
from typing import Any, Dict, List, Optional, Tuple
import uuid

from core.config import get_app_dir
from core.models import (
    COLOR_BW,
    COLOR_LABELS,
    DUPLEX_LABELS,
    DUPLEX_LONG,
    PAGES_PER_SHEET_1,
    PAPER_DEFAULT,
    PrintJob,
    SCALING_FIT,
    SCALING_LABELS,
    normalize_pages_per_sheet,
    normalize_paper_size,
)


@dataclass
class BatchFileItem:
    """Represents one saved file entry inside a named batch."""

    file_path: str
    copies: int = 1
    duplex: str = DUPLEX_LONG
    color: str = COLOR_BW
    scaling: str = SCALING_FIT
    preset_id: str = ""
    split_color_cover: bool = False
    page_range: str = ""
    paper_size: str = PAPER_DEFAULT
    pages_per_sheet: int = PAGES_PER_SHEET_1
    n_up_rtl: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "file_path": self.file_path,
            "copies": max(1, int(self.copies)),
            "duplex": self.duplex,
            "color": self.color,
            "scaling": self.scaling,
            "preset_id": self.preset_id,
            "split_color_cover": bool(self.split_color_cover),
            "page_range": str(self.page_range or "").strip(),
            "paper_size": normalize_paper_size(self.paper_size),
            "pages_per_sheet": normalize_pages_per_sheet(self.pages_per_sheet),
            "n_up_rtl": bool(self.n_up_rtl),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "BatchFileItem":
        duplex = str(data.get("duplex", DUPLEX_LONG))
        if duplex not in DUPLEX_LABELS:
            duplex = DUPLEX_LONG
        color = str(data.get("color", COLOR_BW))
        if color not in COLOR_LABELS:
            color = COLOR_BW
        scaling = str(data.get("scaling", SCALING_FIT))
        if scaling not in SCALING_LABELS:
            scaling = SCALING_FIT
        try:
            copies = max(1, int(data.get("copies", 1)))
        except (TypeError, ValueError):
            copies = 1
        return cls(
            file_path=str(data.get("file_path") or "").strip(),
            copies=copies,
            duplex=duplex,
            color=color,
            scaling=scaling,
            preset_id=str(data.get("preset_id") or ""),
            split_color_cover=bool(data.get("split_color_cover", False)),
            page_range=str(data.get("page_range") or "").strip(),
            paper_size=normalize_paper_size(data.get("paper_size", PAPER_DEFAULT)),
            pages_per_sheet=normalize_pages_per_sheet(
                data.get("pages_per_sheet", PAGES_PER_SHEET_1)
            ),
            n_up_rtl=bool(data.get("n_up_rtl", True)),
        )

    @classmethod
    def from_print_job(cls, job: PrintJob) -> "BatchFileItem":
        return cls(
            file_path=os.path.normpath(os.path.abspath(job.file_path)),
            copies=max(1, int(job.copies)),
            duplex=job.duplex,
            color=job.color,
            scaling=job.scaling,
            preset_id=job.preset_id,
            split_color_cover=bool(job.split_color_cover),
            page_range=str(job.page_range or "").strip(),
            paper_size=normalize_paper_size(job.paper_size),
            pages_per_sheet=normalize_pages_per_sheet(job.pages_per_sheet),
            n_up_rtl=bool(job.n_up_rtl),
        )


@dataclass
class SavedBatch:
    """Represents a named saved batch of print jobs in batches.json."""

    name: str
    items: List[BatchFileItem] = field(default_factory=list)
    preset_id: str = ""
    id: str = field(default_factory=lambda: "batch_" + uuid.uuid4().hex[:10])
    created_at: str = field(
        default_factory=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    )
    updated_at: str = field(
        default_factory=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "preset_id": self.preset_id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "items": [item.to_dict() for item in self.items if item.file_path],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SavedBatch":
        raw_items = data.get("items")
        items: List[BatchFileItem] = []
        if isinstance(raw_items, list):
            for entry in raw_items:
                if isinstance(entry, dict):
                    item = BatchFileItem.from_dict(entry)
                    if item.file_path:
                        items.append(item)
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        return cls(
            id=str(data.get("id") or "batch_" + uuid.uuid4().hex[:10]),
            name=str(data.get("name") or "باقة بدون اسم").strip() or "باقة بدون اسم",
            preset_id=str(data.get("preset_id") or ""),
            created_at=str(data.get("created_at") or now),
            updated_at=str(data.get("updated_at") or now),
            items=items,
        )


class BatchManager:
    """Loads, saves, and validates named study-guide batches in local batches.json."""

    def __init__(self, batches_path: Optional[str] = None) -> None:
        if batches_path is None:
            batches_path = os.path.join(get_app_dir(), "batches.json")
        self.batches_path = os.path.abspath(batches_path)

    def load_all(self) -> List[SavedBatch]:
        """Load all saved batches from batches.json (returns [] if not created yet)."""
        if not os.path.isfile(self.batches_path):
            return []
        try:
            with open(self.batches_path, "r", encoding="utf-8") as fh:
                payload = json.load(fh)
            raw_list = (
                payload.get("batches", [])
                if isinstance(payload, dict)
                else (payload if isinstance(payload, list) else [])
            )
            batches: List[SavedBatch] = []
            for entry in raw_list:
                if isinstance(entry, dict):
                    batches.append(SavedBatch.from_dict(entry))
            return batches
        except (OSError, ValueError):
            backup_path = self.batches_path + ".bak"
            try:
                if os.path.isfile(self.batches_path):
                    os.replace(self.batches_path, backup_path)
            except OSError:
                pass
            return []

    def save_all(self, batches: List[SavedBatch]) -> None:
        """Atomically persist all batches to batches.json with UTF-8 Arabic encoding."""
        parent = os.path.dirname(self.batches_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        tmp_path = self.batches_path + ".tmp"
        payload = {
            "version": 1,
            "batches": [b.to_dict() for b in batches],
        }
        with open(tmp_path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        os.replace(tmp_path, self.batches_path)

    def save_batch(self, batch: SavedBatch) -> SavedBatch:
        """Insert a new batch or update an existing batch with matching id or name."""
        batches = self.load_all()
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        batch.updated_at = now

        replaced = False
        for idx, existing in enumerate(batches):
            if existing.id == batch.id or existing.name.strip() == batch.name.strip():
                batch.id = existing.id
                batch.created_at = existing.created_at
                batches[idx] = batch
                replaced = True
                break

        if not replaced:
            batch.created_at = now
            batches.insert(0, batch)

        self.save_all(batches)
        return batch

    def delete_batch(self, batch_id: str) -> bool:
        """Remove a saved batch by id. Returns True if removed."""
        batches = self.load_all()
        filtered = [b for b in batches if b.id != batch_id]
        if len(filtered) == len(batches):
            return False
        self.save_all(filtered)
        return True

    def find_by_name(self, name: str) -> Optional[SavedBatch]:
        """Return an existing batch matching name (trimmed), or None."""
        cleaned = (name or "").strip()
        if not cleaned:
            return None
        for batch in self.load_all():
            if batch.name.strip() == cleaned:
                return batch
        return None

    @staticmethod
    def validate_batch_files(
        batch: SavedBatch,
    ) -> Tuple[List[BatchFileItem], List[str]]:
        """Separate a saved batch's entries into existing files vs missing/moved paths."""
        valid_items: List[BatchFileItem] = []
        missing_paths: List[str] = []
        for item in batch.items:
            if item.file_path and os.path.isfile(item.file_path):
                valid_items.append(item)
            else:
                missing_paths.append(item.file_path)
        return valid_items, missing_paths
