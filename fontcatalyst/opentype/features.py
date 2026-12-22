"""Write feature code from glyph names and put it in a font.

A font with no features gets the whole set. A font that has features is somebody's finished work, so it only gets the
features asked for by name, and none of its own rules change.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Set

import fontTools.merge.layout  # noqa: F401  (gives the layout tables mapLookups)
from fontTools.feaLib.ast import asFea
from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
from fontTools.ttLib import TTFont

from .naming import Names, read_names
from .structure_checks import _real_type, _subtables, feature_records

# Rules run in this order, ligatures last, so "fi" in small capitals is two small capitals. Fractions come before the
# figure styles, which would otherwise change the digits first.
ORDER = ["smcp", "c2sc", "case", "ordn", "numr", "dnom", "frac", "sups", "subs", "sinf", "onum", "lnum", "tnum", "pnum",
         "zero", "titl", "hist", "swsh", "salt"]
LIGATURE_TAGS = {"dlig", "liga", "clig", "rlig", "hlig", "calt"}
NOT_ALTERNATES = {"aalt", "ccmp", "locl", "rvrn", "rlig", "rclt", "calt", "liga", "clig"}  # not a choice a person makes


@dataclass
class Plan:
    code: str = ""
    rules: Dict[str, int] = field(default_factory=dict)  # feature -> number of rules
    notes: List[str] = field(default_factory=list)


def _rank(tag: str):
    return (ORDER.index(tag) if tag in ORDER else len(ORDER), tag)


def _names(glyphs: Iterable[str]) -> str:
    return " ".join(asFea(g) for g in glyphs)


def installed(font: TTFont, table: str = "GSUB") -> Set[str]:
    """The features that have rules behind them."""
    return {r.FeatureTag for r in feature_records(font, table) if r.Feature.LookupListIndex}


def _lookups_of(font: TTFont, tag: str):
    lookups = font["GSUB"].table.LookupList.Lookup if "GSUB" in font else []
    indices = {i for r in feature_records(font, "GSUB") if r.FeatureTag == tag for i in r.Feature.LookupListIndex}
    return [lookups[i] for i in sorted(indices) if i < len(lookups)]


def _alternates(lookups) -> Dict[str, List[str]]:
    """Glyph -> the glyphs that single and alternate rules offer for it."""
    found: Dict[str, List[str]] = {}
    for lookup in lookups:
        kind = _real_type("GSUB", lookup)
        for subtable in _subtables(lookup) if kind in (1, 3) else ():
            for glyph, out in (subtable.mapping if kind == 1 else subtable.alternates).items():
                for alternate in [out] if kind == 1 else out:
                    if alternate not in found.setdefault(glyph, []):
                        found[glyph].append(alternate)
    return found


def _ligature_letters(font: TTFont) -> set:
    lookups = font["GSUB"].table.LookupList.Lookup if installed(font) else []
    return {
        (first, *ligature.Component)
        for lookup in lookups if _real_type("GSUB", lookup) == 4
        for subtable in _subtables(lookup)
        for first, ligatures in subtable.ligatures.items() for ligature in ligatures
    }


def unused_glyphs(font: TTFont, names: Names) -> Dict[str, List[str]]:
    """Feature -> alternates that nothing in the font reaches. ``aalt`` does not count: it is only a list."""
    reached = set(names.cmap.values())
    if installed(font):
        records = feature_records(font, "GSUB")
        used = {i for r in records if r.FeatureTag != "aalt" for i in r.Feature.LookupListIndex}
        only_aalt = {i for r in records if r.FeatureTag == "aalt" for i in r.Feature.LookupListIndex} - used
        for i, lookup in enumerate(font["GSUB"].table.LookupList.Lookup):
            if i in only_aalt:
                continue
            for subtable in _subtables(lookup):
                for out in (getattr(subtable, "mapping", None) or {}).values():
                    reached.update([out] if isinstance(out, str) else out)
                for out in (getattr(subtable, "alternates", None) or {}).values():
                    reached.update(out)
                for ligatures in (getattr(subtable, "ligatures", None) or {}).values():
                    reached.update(ligature.LigGlyph for ligature in ligatures)
                reached.update(getattr(subtable, "Substitute", None) or [])
    found = {}
    for tag in sorted(names.singles, key=lambda t: (t == "salt", _rank(t))):  # salt may only repeat ss01
        glyphs = [g for g in dict.fromkeys(names.singles[tag].values()) if g not in reached]
        reached.update(glyphs)
        if glyphs:
            found[tag] = glyphs
    for tag, ligatures in names.ligatures.items():
        glyphs = [g for g in ligatures.values() if g not in reached]
        if glyphs:
            found[tag] = glyphs
    return found


def _fraction_rules(names: Names) -> str:
    slash, bar = names.cmap.get(0x2F), names.cmap.get(0x2044)
    tops, bottoms = dict(names.singles.get("numr", {})), names.singles.get("dnom", {})
    tops.pop(slash, None)
    both = [g for g in bottoms if g in tops]
    if both and slash and bar:
        return (f"lookup frac_top {{ {_subs(tops)} sub {asFea(slash)} by {asFea(bar)}; }} frac_top; "
                f"lookup frac_bottom {{ sub [{asFea(bar)} {_names(bottoms[g] for g in both)}] "
                f"[{_names(tops[g] for g in both)}]' by [{_names(bottoms[g] for g in both)}]; }} frac_bottom;")
    ready_made = []
    for code in (0xBC, 0xBD, 0xBE, *range(0x2150, 0x215F)):
        text = [int(c, 16) for c in unicodedata.decomposition(chr(code)).split()[1:]]
        letters = [slash if c == 0x2044 else names.cmap.get(c) for c in text]
        if code in names.cmap and all(letters):
            ready_made.append(f"sub {_names(letters)} by {asFea(names.cmap[code])};")
    return " ".join(ready_made)


def _ordinal_rules(names: Names) -> str:
    rules = []
    for letters, code in (("aA", 0xAA), ("oO", 0xBA)):
        inputs = [names.cmap[ord(c)] for c in letters if ord(c) in names.cmap]
        if names.digits and code in names.cmap and inputs:
            rules.append(f"sub [{_names(names.digits)}] [{_names(inputs)}]' by {asFea(names.cmap[code])};")
    return " ".join(rules)


def _subs(pairs: Dict[str, str]) -> str:
    return " ".join(f"sub {asFea(a)} by {asFea(b)};" for a, b in pairs.items())


def plan_features(font: TTFont, add: Iterable[str] = ()) -> Plan:
    """What to add: everything the names allow in a font without features, otherwise only the features in ``add``."""
    has, wanted, plan = installed(font), list(dict.fromkeys(add)), Plan()
    if has and not wanted:
        plan.notes.append("the font has its own features, so nothing is added. Name the ones you want with --add")
        return plan
    names = read_names(font)
    blocks: Dict[str, str] = {}
    for tag, pairs in names.singles.items():
        if tag in has:  # the font's own rule for a glyph always wins
            own = _alternates(_lookups_of(font, tag))
            pairs = {a: b for a, b in pairs.items() if a not in own}
        if pairs:
            blocks[tag], plan.rules[tag] = _subs(pairs), len(pairs)
    known = _ligature_letters(font)
    for tag, ligatures in names.ligatures.items():
        new = {letters: g for letters, g in ligatures.items() if letters not in known}
        if new:
            blocks[tag] = " ".join(f"sub {_names(letters)} by {asFea(g)};" for letters, g in new.items())
            plan.rules[tag] = len(new)
    for tag, code in (("frac", _fraction_rules(names)), ("ordn", _ordinal_rules(names))):
        if code and tag not in has and tag not in blocks:
            blocks[tag], plan.rules[tag] = code, code.count("sub ")

    if wanted:
        for tag in wanted:
            if tag not in blocks:
                plan.notes.append(f"{tag}: no unused glyphs are named for it")
        blocks = {tag: code for tag, code in blocks.items() if tag in wanted}
        plan.rules = {tag: n for tag, n in plan.rules.items() if tag in wanted}
    if names.doubtful and (not wanted or "liga" in wanted):
        plan.notes.append(f"left out {', '.join(names.doubtful)}: the glyph does not look like its letters")
    if not blocks:
        return plan

    order = sorted((t for t in blocks if t not in LIGATURE_TAGS), key=_rank) + [t for t in ("dlig", "liga") if t in blocks]
    simple = [t for t in order if t in names.singles and t not in LIGATURE_TAGS]
    lines = ["languagesystem DFLT dflt;", "languagesystem latn dflt;"]
    if simple and not has and not wanted:
        lines.append("feature aalt { " + " ".join(f"feature {t};" for t in simple) + " } aalt;")
    lines += [f"feature {tag} {{ {blocks[tag]} }} {tag};" for tag in order]
    plan.code = "\n".join(lines) + "\n"
    plan.rules = {tag: plan.rules[tag] for tag in order}
    return plan


def plan_aalt(font: TTFont, replace: bool = False) -> Plan:
    """An ``aalt`` feature listing every alternate the font's own features offer."""
    plan = Plan()
    if "aalt" in installed(font) and not replace:
        plan.notes.append("aalt is already there. Use --force to replace it")
        return plan
    found: Dict[str, List[str]] = {}
    for tag in sorted(installed(font) - NOT_ALTERNATES, key=_rank):
        for glyph, alternates in _alternates(_lookups_of(font, tag)).items():
            found.setdefault(glyph, []).extend(a for a in alternates if a not in found.get(glyph, []))
    if not found:
        plan.notes.append("no feature offers an alternate to list")
        return plan
    rules = " ".join(f"sub {asFea(g)} from [{_names(alternates)}];" for g, alternates in found.items())
    plan.code, plan.rules = f"feature aalt {{ {rules} }} aalt;\n", {"aalt": len(found)}
    return plan


def apply_plan(font: TTFont, plan: Plan, replace: bool = False) -> None:
    """Compile the plan and add it to GSUB, ahead of the ligatures. ``replace`` drops the features' old rules."""
    scratch = TTFont()
    scratch.setGlyphOrder(font.getGlyphOrder())
    addOpenTypeFeaturesFromString(scratch, plan.code, tables=["GSUB"])
    if not installed(font):
        font["GSUB"] = scratch["GSUB"]
        return
    gsub, new = font["GSUB"].table, scratch["GSUB"].table
    old, added = gsub.LookupList.Lookup, new.LookupList.Lookup
    at = min((i for r in gsub.FeatureList.FeatureRecord if r.FeatureTag in LIGATURE_TAGS
              for i in r.Feature.LookupListIndex), default=len(old))
    moved = [i if i < at else i + len(added) for i in range(len(old))]
    gsub.LookupList.mapLookups(moved)
    gsub.FeatureList.mapLookups(moved)
    for record in getattr(getattr(gsub, "FeatureVariations", None), "FeatureVariationRecord", None) or []:
        for swap in record.FeatureTableSubstitution.SubstitutionRecord:
            swap.Feature.mapLookups(moved)
    placed = range(at, at + len(added))
    new.LookupList.mapLookups(placed)
    new.FeatureList.mapLookups(placed)
    old[at:at] = added

    if not getattr(gsub.ScriptList, "ScriptRecord", None):  # features no script lists: start a list
        gsub.ScriptList = new.ScriptList
        for script in gsub.ScriptList.ScriptRecord:
            script.Script.DefaultLangSys.FeatureIndex = []
    systems = []
    for script in gsub.ScriptList.ScriptRecord:
        systems += [script.Script.DefaultLangSys, *(r.LangSys for r in script.Script.LangSysRecord or [])]
    records = gsub.FeatureList.FeatureRecord
    for tag, lookups in {r.FeatureTag: r.Feature.LookupListIndex for r in new.FeatureList.FeatureRecord}.items():
        listings = {i for i, r in enumerate(records) if r.FeatureTag == tag}
        for i in listings:  # a font often lists a feature once per script or language
            own = [] if replace else records[i].Feature.LookupListIndex
            records[i].Feature.LookupListIndex = sorted({*own, *lookups})
        if not listings:
            records.append(next(r for r in new.FeatureList.FeatureRecord if r.FeatureTag == tag))
            listings = {len(records) - 1}
        for system in filter(None, systems):
            if listings.isdisjoint(system.FeatureIndex):
                system.FeatureIndex.append(max(listings))
