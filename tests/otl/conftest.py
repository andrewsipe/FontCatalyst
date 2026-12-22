"""Shared fixtures for Opentype_Tools tests."""

from __future__ import annotations


from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen


def _empty_glyph():
    pen = TTGlyphPen(None)
    pen.moveTo((0, 0))
    pen.lineTo((10, 0))
    pen.lineTo((10, 10))
    pen.closePath()
    return pen.glyph()


def minimal_font(glyph_names: list[str]):
    """Build a minimal TrueType font with the given glyph names."""
    fb = FontBuilder(1000, isTTF=True)
    empty = _empty_glyph()
    fb.setupGlyf({name: empty for name in glyph_names})
    fb.setupGlyphOrder(glyph_names)
    cmap = {}
    if "a" in glyph_names:
        cmap[97] = "a"
    if "A" in glyph_names:
        cmap[65] = "A"
    if "one" in glyph_names:
        cmap[49] = "one"
    fb.setupCharacterMap(cmap or {0xA0: ".notdef"})
    return fb.font
