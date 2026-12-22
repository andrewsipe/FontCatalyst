"""
Wrapper helper functions for OpenType table scaffolding and enrichment.

Functions for creating OpenType tables (cmap, GDEF, GSUB, GPOS) and enriching fonts
with inferred features like ligatures and kerning.
"""

import re
import unicodedata
import warnings
from typing import Dict, List, Optional, Set, Tuple

from fontTools.agl import toUnicode
from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
from fontTools.ttLib import TTFont, newTable
from fontTools.ttLib.tables import otTables
from fontTools.ttLib.tables._c_m_a_p import CmapSubtable

from .models import SPECIAL_GLYPHS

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
        messages.append("Unable to derive any Unicode mapping from glyph names")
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
        summary = f"Created Unicode cmap ({fmt})"
    else:
        summary = f"Added Windows Unicode subtable(s) ({fmt})"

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


def _invert_best_cmap(font: TTFont) -> Dict[str, List[int]]:
    """Return mapping glyphName -> list of codepoints from best cmap."""
    inv: Dict[str, List[int]] = {}
    try:
        best = font.getBestCmap() or {}
    except Exception:
        best = {}
    for cp, gname in best.items():
        inv.setdefault(gname, []).append(cp)
    return inv


def _glyph_name_suggests_mark(glyph_name: str) -> bool:
    """True when a glyph name looks like a combining mark, not e.g. ``trademark``."""
    lower = glyph_name.lower()
    if lower in {"mark", "comb"}:
        return True
    if lower.endswith("comb"):
        return True
    parts = re.split(r"[._-]", lower)
    return "comb" in parts or "mark" in parts


def detect_mark_glyphs(font: TTFont) -> Set[str]:
    """Detect mark glyphs by Unicode categories and naming conventions."""
    inv = _invert_best_cmap(font)
    marks: Set[str] = set()
    for g, cps in inv.items():
        for cp in cps:
            cat = unicodedata.category(chr(cp))
            if cat in ("Mn", "Mc", "Me"):
                marks.add(g)
                break
    for g in font.getGlyphOrder():
        if _glyph_name_suggests_mark(g):
            marks.add(g)
    return marks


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


def fea_target_tables(feature_text: str) -> List[str]:
    """Limit feaLib compilation so GPOS-only kern FEA does not wipe GSUB (and vice versa)."""
    text = feature_text or ""
    tables: List[str] = []
    has_kern = bool(re.search(r"feature\s+kern\s*\{", text))
    has_pos = bool(re.search(r"^\s*pos\s+", text, re.MULTILINE))
    has_sub = bool(re.search(r"^\s*sub\s+", text, re.MULTILINE))
    has_gsub_feature = bool(re.search(r"feature\s+(?!kern\b)\w+\s*\{", text))

    if has_kern or has_pos:
        tables.append("GPOS")
    if has_sub or has_gsub_feature:
        tables.append("GSUB")
    return tables or ["GSUB", "GPOS"]


def ensure_otl_scaffolding(font: TTFont) -> bool:
    """Add empty GSUB, GPOS and GDEF tables where the font has none. Returns True when one was added."""
    return any([create_gsub(font), create_gpos(font), create_gdef(font)])


def apply_feature_text(font: TTFont, feature_text: str) -> Tuple[bool, str]:
    """Compile feature text into the font. feaLib REPLACES the whole table it writes, so only use this on an empty one."""
    if not feature_text:
        return False, ""
    try:
        addOpenTypeFeaturesFromString(font, feature_text, tables=fea_target_tables(feature_text))
        return True, "features compiled"
    except Exception as e:
        return False, f"feature build failed: {e}"


def add_gdef_data(font: TTFont, *, classes: bool, ligatures: List[Tuple[List[str], str]]) -> bool:
    """Add glyph classes and ligature caret positions to GDEF. Whatever GDEF already holds is kept."""
    create_gdef(font)
    gdef = font["GDEF"].table
    changed = False

    if classes and not getattr(gdef.GlyphClassDef, "classDefs", None):
        marks = detect_mark_glyphs(font)
        ligature_glyphs = {glyph for _, glyph in ligatures}
        gdef.GlyphClassDef = otTables.GlyphClassDef()
        gdef.GlyphClassDef.classDefs = {
            g: 3 if g in marks else 2 if g in ligature_glyphs else 1 for g in font.getGlyphOrder()
        }
        changed = True

    if ligatures and not gdef.LigCaretList:
        advances = font["hmtx"].metrics
        carets = {}
        for components, glyph in ligatures:
            advance, n = advances.get(glyph, (0, 0))[0], len(components)
            if n >= 2 and advance > 0:
                carets[glyph] = [int(advance * i / n) for i in range(1, n)]  # evenly spaced
        if carets:
            coverage = otTables.Coverage()
            coverage.glyphs = sorted(carets, key=font.getGlyphID)
            caret_list = otTables.LigCaretList()
            caret_list.Coverage = coverage
            caret_list.LigGlyph = []
            for glyph in coverage.glyphs:
                entry = otTables.LigGlyph()
                entry.CaretValue = []
                for x in carets[glyph]:
                    value = otTables.CaretValue()
                    value.Format = 1
                    value.Coordinate = x
                    entry.CaretValue.append(value)
                entry.CaretCount = len(entry.CaretValue)
                caret_list.LigGlyph.append(entry)
            caret_list.LigGlyphCount = len(caret_list.LigGlyph)
            gdef.LigCaretList = caret_list
            changed = True
    return changed
