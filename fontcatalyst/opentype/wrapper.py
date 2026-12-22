"""The wrap step: add the OpenType tables a font lacks, and fill them from what the font already holds.

Wrap only adds. Rules, features and glyph classes that are already in the font stay as they are.
"""

from __future__ import annotations

import unicodedata
import warnings
from typing import Dict, List, Optional, Set, Tuple

from fontTools.agl import toUnicode
from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
from fontTools.ttLib import TTFont, newTable
from fontTools.ttLib.tables import otTables
from fontTools.ttLib.tables._c_m_a_p import CmapSubtable

SPECIAL_GLYPHS = {".notdef", ".null", "nonmarkingreturn"}  # never stand for a character


def _derive_unicode_map_from_glyph_names(font: TTFont) -> Dict[int, str]:
    """Derive a Unicode mapping from glyph names using AGL rules."""
    mapping: Dict[int, str] = {}
    for glyph_name in font.getGlyphOrder():
        if glyph_name in SPECIAL_GLYPHS:
            continue
        try:
            uni = toUnicode(glyph_name)
        except Exception:
            uni = None
        if not uni:
            continue
        if len(uni) != 1:
            continue
        cp = ord(uni)
        if cp not in mapping:
            mapping[cp] = glyph_name
    return mapping


def _font_has_windows_unicode_cmap(font: TTFont) -> bool:
    """Check if font has Windows Unicode cmap."""
    if "cmap" not in font:
        return False
    try:
        for sub in font["cmap"].tables:
            if sub.platformID == 3 and sub.platEncID in (1, 10):
                if getattr(sub, "cmap", None):
                    return True
    except Exception:
        return False
    return False


def create_cmap(font: TTFont) -> Tuple[bool, List[str]]:
    """Ensure a Windows Unicode cmap exists."""
    messages: List[str] = []

    existing_best = {}
    try:
        existing_best = font.getBestCmap() or {}
    except Exception:
        existing_best = {}

    if existing_best and _font_has_windows_unicode_cmap(font):
        messages.append("Unicode cmap present; no change")
        return False, messages

    derived = _derive_unicode_map_from_glyph_names(font)
    if existing_best:
        for cp, g in existing_best.items():
            derived.setdefault(cp, g)

    if not derived:
        messages.append("no Unicode cmap, and the glyph names do not say which characters they are")
        return False, messages

    need_u32 = any(cp > 0xFFFF for cp in derived)

    # Same predicate as branch below — drives user message (don't rely on
    # "cmap" in font after we assign font["cmap"] later).
    using_new_cmap_shell = "cmap" not in font

    if using_new_cmap_shell:
        cmap_table = newTable("cmap")
        cmap_table.tableVersion = 0
        cmap_table.tables = []
    else:
        cmap_table = font["cmap"]

    bmp_map = {cp: g for cp, g in derived.items() if cp <= 0xFFFF}
    if bmp_map:
        st4 = CmapSubtable.newSubtable(4)
        st4.platformID = 3
        st4.platEncID = 1
        st4.language = 0
        st4.cmap = bmp_map
        cmap_table.tables.append(st4)

    if need_u32:
        st12 = CmapSubtable.newSubtable(12)
        st12.platformID = 3
        st12.platEncID = 10
        st12.language = 0
        st12.cmap = derived
        cmap_table.tables.append(st12)

    fmt = "format 4" + (" + 12" if need_u32 else "")
    if using_new_cmap_shell:
        summary = f"add a Unicode cmap ({fmt})"
    else:
        summary = f"add a Windows Unicode cmap ({fmt})"

    font["cmap"] = cmap_table
    messages.append(summary)
    return True, messages


def create_gdef(font: TTFont) -> bool:
    """Add an empty GDEF table. Returns False when the font already has one."""
    if "GDEF" in font:
        return False
    gdef = newTable("GDEF")
    gdef.table = otTables.GDEF()
    gdef.table.Version = 0x00010000
    gdef.table.GlyphClassDef = None
    gdef.table.AttachList = None
    gdef.table.LigCaretList = None
    gdef.table.MarkAttachClassDef = None
    gdef.table.MarkGlyphSetsDef = None
    font["GDEF"] = gdef
    return True


def empty_otl_table(table_cls: type) -> object:
    """Create empty GSUB/GPOS-style OTL table structure (ScriptList, FeatureList, LookupList)."""
    tbl = table_cls()
    tbl.Version = 0x00010000
    sl = otTables.ScriptList()
    sl.ScriptCount = 0
    sl.ScriptRecord = []
    fl = otTables.FeatureList()
    fl.FeatureCount = 0
    fl.FeatureRecord = []
    ll = otTables.LookupList()
    ll.LookupCount = 0
    ll.Lookup = []
    tbl.ScriptList = sl
    tbl.FeatureList = fl
    tbl.LookupList = ll
    return tbl


def create_gpos(font: TTFont) -> bool:
    """Add an empty GPOS table. Returns False when the font already has one."""
    if "GPOS" in font:
        return False
    gpos = newTable("GPOS")
    gpos.table = empty_otl_table(otTables.GPOS)
    font["GPOS"] = gpos
    return True


def create_gsub(font: TTFont) -> bool:
    """Add an empty GSUB table. Returns False when the font already has one."""
    if "GSUB" in font:
        return False
    gsub = newTable("GSUB")
    gsub.table = empty_otl_table(otTables.GSUB)
    font["GSUB"] = gsub
    return True


def build_kern_feature_text(font: TTFont) -> Optional[str]:
    """Build kern feature text from legacy kern table."""
    if "kern" not in font:
        return None
    try:
        k = font["kern"]
        subtables = getattr(k, "kernTables", None) or getattr(k, "tables", None)
    except Exception:
        return None
    if not subtables:
        return None
    glyph_order = set(font.getGlyphOrder())
    rules: List[str] = []
    for st in subtables:
        try:
            if getattr(st, "format", 0) != 0:
                continue
            table = getattr(st, "kernTable", None)
            if not table:
                continue
            for (left_glyph, right_glyph), val in table.items():
                if not isinstance(left_glyph, str) or not isinstance(right_glyph, str):
                    try:
                        left_glyph = font.getGlyphOrder()[left_glyph]
                        right_glyph = font.getGlyphOrder()[right_glyph]
                    except Exception:
                        continue
                if val == 0:
                    continue
                if left_glyph not in glyph_order or right_glyph not in glyph_order:
                    warnings.warn(
                        f"kern pair references missing glyph(s): "
                        f"{left_glyph!r} {right_glyph!r}; skipping",
                        UserWarning,
                        stacklevel=2,
                    )
                    continue
                rules.append(f"  pos {left_glyph} {right_glyph} {val};")
        except Exception:
            continue
    if not rules:
        return None
    return "\n".join(["feature kern {", *rules, "} kern;"])


def detect_mark_glyphs(font: TTFont) -> Set[str]:
    """Glyphs that attach to a letter: combining characters, their alternates, and names ending in "comb" or "cmb"."""
    marks = {g for code, g in (font.getBestCmap() or {}).items() if unicodedata.category(chr(code)) == "Mn"}
    return marks | {g for g in font.getGlyphOrder() if g.split(".")[0] in marks or g.split(".")[0].endswith(("comb", "cmb"))}


def _lookup_count(font: TTFont, table: str) -> int:
    lookups = getattr(font[table].table, "LookupList", None) if table in font else None
    return len(lookups.Lookup) if lookups else 0


def wrap_font(font: TTFont) -> Tuple[List[str], List[str]]:
    """Add what is missing, in memory. Returns (what was added, problems)."""
    done: List[str] = []
    problems: List[str] = []
    empty = not (_lookup_count(font, "GSUB") or _lookup_count(font, "GPOS"))
    if not empty and all(table in font for table in ("cmap", "GSUB", "GPOS", "GDEF")):
        return done, problems

    if not _font_has_windows_unicode_cmap(font):
        added, messages = create_cmap(font)
        (done if added else problems).extend(messages)
    # feaLib replaces the whole GPOS table, so the old kern table is only copied into a GPOS with nothing in it
    kerning = build_kern_feature_text(font) if not _lookup_count(font, "GPOS") else None
    created = [name for name, create in (("GSUB", create_gsub), ("GPOS", create_gpos), ("GDEF", create_gdef)) if create(font)]
    if created:
        done.append(f"add {', '.join(created)}")
    if kerning:
        try:
            addOpenTypeFeaturesFromString(font, kerning, tables=["GPOS"])
            done.append(f"copy {kerning.count(' pos ')} old kern pairs to GPOS")
        except Exception as e:
            problems.append(f"the old kern table was not copied to GPOS: {e}")
    gdef = font["GDEF"].table
    marks = detect_mark_glyphs(font)
    if marks and not getattr(gdef.GlyphClassDef, "classDefs", None):
        gdef.GlyphClassDef = otTables.GlyphClassDef()
        gdef.GlyphClassDef.classDefs = {g: 3 if g in marks else 1 for g in font.getGlyphOrder()}
        done.append(f"mark {len(marks)} combining accents in GDEF")
    return done, problems
