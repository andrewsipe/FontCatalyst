"""Coverage sorting for OpenType fonts. The sorter itself lives in FontCore (``core_coverage_sort``); this adds the console output."""

from typing import Tuple

from fontTools.ttLib import TTFont

import FontCore.core_console_styles as cs
from FontCore.core_coverage_sort import sort_coverage_tables_in_font as _sort
from FontCore.core_coverage_sort import watch_unsorted_coverage


def open_font_noting_unsorted(path, **options) -> Tuple[TTFont, bool]:
    """Open a font and read its layout tables. Returns (font, the file holds an out-of-order Coverage).

    fontTools repairs one kind of out-of-order Coverage as it reads a table, so afterwards the font looks sorted while
    the file is not. It reads a table on first use, not when the font is opened, so the tables are read here.
    """
    with watch_unsorted_coverage() as watch:
        font = TTFont(path, lazy=False, **options)
        for tag in ("GSUB", "GPOS", "GDEF"):
            try:
                font.get(tag)
            except Exception:
                pass  # a table that cannot be read is reported by whoever uses it
    return font, watch.fired


def sort_coverage_tables_in_font(font: TTFont, verbose: bool = False) -> Tuple[int, int]:
    """Sort every Coverage table in ``font`` by glyph ID (in place). Returns ``(total, sorted_count)``."""
    report = (lambda line: cs.StatusIndicator("info").add_message(line).emit()) if verbose else None
    return _sort(font, report=report)
