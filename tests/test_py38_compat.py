# -*- coding: utf-8 -*-
"""Static verification of Python 3.8.10 compatibility and PyQt5 signal bindings."""
from __future__ import annotations

import ast
import os
import re
from typing import List


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _iter_python_files() -> List[str]:
    py_files: List[str] = []
    for root, dirs, files in os.walk(PROJECT_ROOT):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", "venv", ".git", "build", "dist")]
        for fname in files:
            if fname.endswith(".py"):
                py_files.append(os.path.join(root, fname))
    return sorted(py_files)


def test_all_files_parse_with_python_38_grammar() -> None:
    """Guarantee zero Python 3.9+ syntax across the entire project."""
    files = _iter_python_files()
    assert len(files) >= 8

    for path in files:
        with open(path, "r", encoding="utf-8") as fh:
            source = fh.read()
        # ast.parse with feature_version=(3, 8) fails on match/case, parenthesized
        # context managers, PEP 604 runtime syntax where unsupported, etc.
        tree = ast.parse(source, filename=path, feature_version=(3, 8))
        assert tree is not None


def test_no_python_39_plus_apis_or_pep604_unions() -> None:
    """Check that Python 3.9+ methods/kwargs and PEP 604 unions are absent."""
    forbidden_patterns = [
        (r"\bcancel_futures\s*=", "ThreadPoolExecutor.shutdown(cancel_futures=...) requires Python 3.9+"),
        (r"\.removeprefix\(", "str.removeprefix requires Python 3.9+"),
        (r"\.removesuffix\(", "str.removesuffix requires Python 3.9+"),
        (r"\bis_relative_to\(", "Path.is_relative_to requires Python 3.9+"),
        (r"@functools\.cache\b", "functools.cache requires Python 3.9+"),
        (r"dataclass\([^)]*slots\s*=", "dataclass(slots=True) requires Python 3.10+"),
        (r"Qt\.LayoutDirection\.", "PyQt6 scoped enum used instead of PyQt5 Qt.RightToLeft"),
        (r"Qt\.ItemFlag\.", "PyQt6 scoped enum used instead of PyQt5 Qt.ItemIs*"),
        (r"Qt\.CheckState\.", "PyQt6 scoped enum used instead of PyQt5 Qt.Checked"),
    ]

    for path in _iter_python_files():
        if os.path.basename(path) == "test_py38_compat.py":
            continue
        with open(path, "r", encoding="utf-8") as fh:
            content = fh.read()
        for pattern, reason in forbidden_patterns:
            assert not re.search(pattern, content), "{0}: {1}".format(path, reason)


def test_pyqt5_signal_declarations_and_connections() -> None:
    """Verify every declared pyqtSignal in ui/main_window.py is connected and emitted."""
    mw_path = os.path.join(PROJECT_ROOT, "ui", "main_window.py")
    with open(mw_path, "r", encoding="utf-8") as fh:
        source = fh.read()

    declared = re.findall(r"^\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*=\s*pyqtSignal\(", source, re.M)
    assert len(declared) >= 8

    for sig_name in declared:
        assert ".{0}.emit(".format(sig_name) in source, (
            "Signal {0} is declared but never emitted".format(sig_name)
        )
        assert ".{0}.connect(".format(sig_name) in source, (
            "Signal {0} is declared but never connected".format(sig_name)
        )
