"""Work out from glyph names which feature each alternate belongs to.

The endings are the ones font editors read when they write features themselves: ``a.sc`` is the small capital of ``a``,
``one.tf`` a tabular lining one, ``f_i`` a ligature. Names that say nothing are left alone.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Dict, List, Tuple

from fontTools.pens.boundsPen import BoundsPen
from fontTools.ttLib import TTFont

from .wrapper import detect_mark_glyphs

# Ending -> feature. "sc" is sorted into smcp or c2sc by the letter it belongs to.
ENDINGS = {
    "sc": "sc", "smcp": "sc", "smallcap": "sc", "small": "sc", "c2sc": "c2sc",
    "sups": "sups", "superior": "sups", "sup": "sups",
    "subs": "subs", "sub": "subs", "inferior": "subs", "inf": "subs", "sinf": "sinf",
    "numr": "numr", "numerator": "numr", "num": "numr",
    "dnom": "dnom", "denominator": "dnom", "den": "dnom",
    "case": "case", "cap": "case", "uc": "case",
    "zero": "zero", "slash": "zero", "slashed": "zero",
    "ordn": "ordn", "ord": "ordn", "swsh": "swsh", "swash": "swsh",
    "titl": "titl", "hist": "hist", "salt": "salt", "alt": "salt",
}
# Figure ending -> (tabular, oldstyle). None means "the same as the font's default figures".
FIGURES = {
    "tf": (1, 0), "tlf": (1, 0), "lt": (1, 0), "tosf": (1, 1), "taboldstyle": (1, 1), "ot": (1, 1),
    "lf": (0, 0), "plf": (0, 0), "lp": (0, 0), "osf": (0, 1), "posf": (0, 1), "op": (0, 1),
    "tab": (1, None), "tnum": (1, None), "tabular": (1, None),
    "prop": (0, None), "pnum": (0, None), "proportional": (0, None),
    "onum": (None, 1), "oldstyle": (None, 1), "old": (None, 1), "lnum": (None, 0), "lining": (None, 0),
}
UNDOTTED = re.compile(r"(\w+?)(small|oldstyle|superior|inferior|numerator|denominator)")  # Asmall, oneoldstyle
WRITABLE = re.compile(r"[A-Za-z_][A-Za-z0-9._-]*")  # a name feature code can hold
F_LIGATURES = {0xFB00: "ff", 0xFB01: "fi", 0xFB02: "fl", 0xFB03: "ffi", 0xFB04: "ffl"}
SUPERIORS = dict(zip("0123456789", (0x2070, 0xB9, 0xB2, 0xB3, *range(0x2074, 0x207A))))
INFERIORS = dict(zip("0123456789", range(0x2080, 0x208A)))


@dataclass
class Names:
    singles: Dict[str, Dict[str, str]]  # feature -> {glyph: its alternate}
    ligatures: Dict[str, Dict[Tuple[str, ...], str]]  # "liga" and "dlig" -> {letters: ligature glyph}
    doubtful: List[str]  # ligature glyphs that do not look like their letters
    cmap: Dict[int, str]
    digits: List[str]  # the ten default figures, or empty


def _ending(token: str):
    match = re.fullmatch(r"(ss|cv)(\d\d?)", token.lower())
    if match:
        number = int(match[2])
        return f"{match[1]}{number:02d}" if 1 <= number <= (20 if match[1] == "ss" else 99) else None
    return ENDINGS.get(token.lower())


def _figure_style(tokens, default=(None, None)):
    style = list(default)
    for token in tokens:
        for i, value in enumerate(FIGURES[token.lower()]):
            if value is not None:
                style[i] = value
    return tuple(style)


def _bounds(glyphs, name):
    pen = BoundsPen(glyphs)
    glyphs[name].draw(pen)
    return pen.bounds


def looks_like_its_letters(font: TTFont, glyphs, letters, ligature) -> bool:
    """Whether the ligature glyph is about as tall and as wide as its letters side by side.

    Old fonts keep stars, crosses or blanks in the fi and fl slots, and those must not replace the letters."""
    advance = font["hmtx"].metrics
    x, boxes = 0, []
    for letter in letters:
        box = _bounds(glyphs, letter)
        if box:
            boxes.append(box)
        x += advance[letter][0]
    if not boxes:
        return False
    drawn = _bounds(glyphs, ligature)
    if not drawn:
        return False
    bottom, top = min(b[1] for b in boxes), max(b[3] for b in boxes)
    slack = 0.2 * (top - bottom)
    return abs(drawn[1] - bottom) <= slack and abs(drawn[3] - top) <= slack and advance[ligature][0] >= 0.7 * x


def _add_figures(font, glyphs, variants, digits, put):
    """onum, lnum, tnum, pnum and case from the figure styles a font has."""
    normal = {d.split(".")[0]: d for d in digits}
    styles = {_figure_style(t) for stem in normal for t, _ in variants[stem]}
    widths = {font["hmtx"][d][0] for d in digits}
    boxes = [_bounds(glyphs, d) or (0, 0, 0, 0) for d in digits]
    drawn = (int(len(widths) == 1),
             int(boxes[3][1] < -0.08 * font["head"].unitsPerEm or boxes[1][3] < 0.85 * boxes[6][3]))
    # The default figures are the style that has no ending of its own. Measure them only when names leave a choice.
    unnamed = [s for s in ((0, 0), (1, 0), (0, 1), (1, 1)) if s not in styles]
    default = drawn if drawn in unnamed or not unnamed else unnamed[0]
    own = digits[0].split(".")[1:]
    if own and all(t.lower() in FIGURES for t in own):  # the normal zero is itself called zero.lining.tabular
        default = _figure_style(own, drawn)
    for stem, found in variants.items():
        base = normal.get(stem, stem)
        if base not in glyphs:
            continue
        by_style = {default: base}
        for tokens, glyph in found:
            by_style.setdefault(_figure_style(tokens, default), glyph)
        for (tabular, oldstyle), glyph in by_style.items():
            def to(tag, *wanted):
                target = next((by_style[s] for s in wanted if s in by_style), None)
                if target:
                    put(tag, glyph, target)
            if oldstyle:
                to("lnum", (tabular, 0), (1 - tabular, 0))
                to("case", (tabular, 0))
            else:
                to("onum", (tabular, 1), (1 - tabular, 1))
            to("pnum" if tabular else "tnum", (1 - tabular, oldstyle))


def _ligatures(font, glyphs, order, cmap, usable):
    found = {}
    for glyph in order:
        base, _, ending = glyph.partition(".")
        if "_" in base and ending.lower() in ("", "liga", "dlig"):
            letters = tuple(
                part if part in usable else cmap.get(int(part[3:], 16)) if re.fullmatch("uni[0-9A-F]{4}", part) else None
                for part in base.split("_"))
            if len(letters) > 1 and all(letters):
                found.setdefault(letters, (glyph, ending.lower()))
    for code, text in F_LIGATURES.items():
        letters = tuple(cmap.get(ord(c)) for c in text)
        glyph = cmap.get(code) or (text if text in usable else None)
        if glyph and all(letters):
            found.setdefault(letters, (glyph, "liga"))

    # In a monospaced font a ligature would squeeze two letters into one cell.
    monospaced = len({font["hmtx"][cmap[ord(c)]][0] for c in "imwal" if ord(c) in cmap}) == 1
    common = {cmap.get(ord(c)) for c in "fijlbhkt"}
    marks = detect_mark_glyphs(font)
    ligatures, doubtful = {"liga": {}, "dlig": {}}, []
    for letters, (glyph, ending) in found.items():
        if not marks.isdisjoint(letters):  # a stacked accent, such as brevecomb_acutecomb
            continue
        tag = ending or ("liga" if letters[0] == cmap.get(ord("f")) and common.issuperset(letters) else "dlig")
        if tag == "liga" and monospaced:
            continue
        if tag == "liga" and not looks_like_its_letters(font, glyphs, letters, glyph):
            doubtful.append(glyph)
            continue
        ligatures[tag][letters] = glyph
    return ligatures, doubtful


def read_names(font: TTFont) -> Names:
    order = [g for g in font.getGlyphOrder() if WRITABLE.fullmatch(g)]
    usable = set(order)
    cmap = {code: g for code, g in sorted((font.getBestCmap() or {}).items()) if g in usable}
    capitals = {g for code, g in cmap.items() if chr(code).isupper()}
    digits = [cmap[c] for c in range(48, 58) if c in cmap]
    if len(set(digits)) < 10:
        digits = []
    glyphs = font.getGlyphSet()
    singles: Dict[str, Dict[str, str]] = {}
    figures = defaultdict(list)

    def put(tag, glyph, alternate):
        if glyph != alternate:
            singles.setdefault(tag, {}).setdefault(glyph, alternate)

    split = [(glyph, *glyph.split(".")) for glyph in order]
    split += [(g, m[1], m[2], *tokens) for g, base, *tokens in split
              if (m := UNDOTTED.fullmatch(base)) and m[1] in usable]  # last, so a dotted name wins
    for glyph, base, *tokens in split:
        if not tokens:
            continue
        if all(t.lower() in FIGURES for t in tokens):
            figures[base].append((tokens, glyph))
            continue
        for i in range(len(tokens) - 1, -1, -1):
            tag, plain = _ending(tokens[i]), ".".join([base, *tokens[:i], *tokens[i + 1:]])
            if tag and plain in usable:
                put(("c2sc" if base in capitals else "smcp") if tag == "sc" else tag, plain, glyph)

    # One set of small capitals serves both features, whichever letter it is named after.
    small, from_capitals = dict(singles.get("smcp", {})), dict(singles.get("c2sc", {}))
    for code, lower in cmap.items():
        capital = cmap.get(ord(chr(code).upper())) if len(chr(code).upper()) == 1 else None
        if capital and capital != lower:
            if lower in small:
                put("c2sc", capital, small[lower])
            elif capital in from_capitals:
                put("smcp", lower, from_capitals[capital])

    if digits:
        _add_figures(font, glyphs, figures, digits, put)
        for tag, codes in (("sups", SUPERIORS), ("subs", INFERIORS)):
            for digit, code in codes.items():
                if code in cmap:
                    put(tag, cmap[ord(digit)], cmap[code])
    for tag, twin in (("subs", "sinf"), ("sinf", "subs"), ("salt", "ss01")):  # apps look for either one
        if tag not in singles and twin in singles:
            singles[tag] = dict(singles[twin])

    ligatures, doubtful = _ligatures(font, glyphs, order, cmap, usable)
    return Names(singles, ligatures, doubtful, cmap, digits)
