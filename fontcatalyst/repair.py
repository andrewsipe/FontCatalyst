"""Repairs Font Catalyst will actually run. Each one matches a review finding."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from fontTools.ttLib import TTFont

from FontCore.core_coverage_sort import sort_coverage_tables_in_font


def apply_structure(font: TTFont) -> int:
    """Sort coverage tables and PairPos records in memory. Returns change count."""
    _total, changed = sort_coverage_tables_in_font(font)
    return changed


def dump_ttx(source: Path, dest: Path) -> None:
    """Write `source` to `dest` as TTX XML. Raises RuntimeError on failure. The font itself is not changed."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    dump = subprocess.run(
        # through this Python, because installing FontCatalyst does not put a `ttx` command on PATH
        [sys.executable, "-m", "fontTools.ttx", "-q", "--no-recalc-timestamp", "-o", str(dest), str(source)],
        capture_output=True,
        text=True,
        timeout=300,
    )
    if dump.returncode != 0 or not dest.is_file():
        raise RuntimeError(f"ttx dump failed: {(dump.stderr or '').strip() or 'no error text from ttx'}")
