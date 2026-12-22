"""
Shared utilities for OpenType tools.

File handling, backup, and font collection utilities.
"""

import shutil
from pathlib import Path
from typing import List

from fontTools.ttLib import TTFont

import FontCore.core_console_styles as cs
from FontCore.core_file_collector import collect_font_files_with_rich_progress


# Subfolder beside the font; numbered copies stay out of the main folder.
_FONT_BACKUPS_DIRNAME = "backups"


def backup_font(font_path: Path) -> Path:
    """
    Copy the font into a ``backups`` directory next to the source file.

    Names use ``Stem_001.ext``, ``Stem_002.ext``, … so originals in the font folder stay clean.

    Args:
        font_path: Path to font file to backup

    Returns:
        Path to the copied backup file
    """
    font_path = Path(font_path)
    stem = font_path.stem
    suffix = font_path.suffix
    backup_root = font_path.parent / _FONT_BACKUPS_DIRNAME
    backup_root.mkdir(parents=True, exist_ok=True)

    counter = 1
    while True:
        backup_path = backup_root / f"{stem}_{counter:03d}{suffix}"
        if not backup_path.exists():
            break
        counter += 1

    shutil.copy2(font_path, backup_path)
    return backup_path


def layout_inventory(font: TTFont) -> set:
    """What a save must never lose: each feature a script and language can use, and GDEF's glyph classes."""
    found = set()
    for table in ("GSUB", "GPOS"):
        if table not in font:
            continue
        layout = font[table].table
        records = getattr(layout.FeatureList, "FeatureRecord", None) or []
        for srec in getattr(layout.ScriptList, "ScriptRecord", None) or []:
            languages = [("dflt", srec.Script.DefaultLangSys)]
            languages += [(r.LangSysTag, r.LangSys) for r in srec.Script.LangSysRecord or []]
            for language, system in languages:
                for i in getattr(system, "FeatureIndex", None) or []:
                    if i < len(records) and records[i].Feature.LookupListIndex:
                        found.add((table, srec.ScriptTag, language, records[i].FeatureTag))
    if "GDEF" in font and getattr(font["GDEF"].table.GlyphClassDef, "classDefs", None):
        found.add(("GDEF", "", "", "glyph classes"))
    return found


def check_nothing_lost(font: TTFont, font_path: Path) -> None:
    """Raise when ``font`` no longer has a feature or the glyph classes that the file at ``font_path`` has."""
    with TTFont(font_path) as original:
        lost = layout_inventory(original) - layout_inventory(font)
    if lost:
        names = sorted({item[-1] for item in lost})
        raise RuntimeError(f"not saved: it would lose {', '.join(names)}. The file was not changed.")


def atomic_ttfont_save(font: TTFont, font_path: Path) -> None:
    """
    Save font over ``font_path`` via a sibling ``*.tmp`` file and atomic replace.

    Refuses to save when a feature or the glyph classes would be lost. An interrupted save never leaves a truncated file.
    """
    dest = Path(font_path)
    check_nothing_lost(font, dest)
    tmp_path = dest.parent / (dest.name + ".tmp")
    font.save(tmp_path)
    tmp_path.replace(dest)


def collect_font_files_flow(paths: List[str], recursive: bool = False) -> List[Path]:
    """The .ttf and .otf files to work on. Copies in a ``backups`` folder are left out unless that folder is named."""
    for path in paths:
        if not Path(path).expanduser().exists():
            cs.StatusIndicator("warning").add_message(f"{path}: no such file or folder").emit()
    collected = collect_font_files_with_rich_progress(
        paths,
        recursive=recursive,
        allowed_extensions={".ttf", ".otf"},
        description="Scanning fonts",
    )
    named = {Path(p).expanduser().resolve() for p in paths}
    fonts = [Path(p) for p in collected]
    kept = [f for f in fonts if f.parent.name != _FONT_BACKUPS_DIRNAME or named & {f, f.parent}]
    if len(kept) < len(fonts):
        cs.StatusIndicator("info").add_message(f"Left out {len(fonts) - len(kept)} font(s) in backups folders").emit()
    return kept
