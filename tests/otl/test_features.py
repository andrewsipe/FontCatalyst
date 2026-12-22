"""Features built from glyph names: which ones, in what order, and only where they belong."""

from __future__ import annotations

import pytest
from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
from fontTools.ttLib import TTFont

from fontcatalyst.opentype.cli import main
from fontcatalyst.opentype.features import apply_plan, plan_aalt, plan_features, unused_glyphs
from fontcatalyst.opentype.naming import read_names
from otl.conftest import _empty_glyph
from otl.test_nothing_is_lost import make, tags

DIGITS = "zero one two three four five six seven eight nine".split()


def font(tmp_path, extra=(), fea="", cmap=None, change=None):
    def setup(f):
        for table in f["cmap"].tables:
            table.cmap.update(cmap or {})
            table.cmap.update({48 + i: d for i, d in enumerate(DIGITS) if d in extra})
        if change:
            change(f)
        if fea:
            addOpenTypeFeaturesFromString(f, fea)

    return TTFont(make(tmp_path / "Probe.ttf", extra, change=setup))


def singles(f):
    return read_names(f).singles


def run(f, text, *features):
    """Apply every rule of the named features in lookup order, the way a layout engine does. Single and ligature only."""
    gsub, glyphs = f["GSUB"].table, list(text)
    wanted = {i for r in gsub.FeatureList.FeatureRecord if r.FeatureTag in features for i in r.Feature.LookupListIndex}
    for i in sorted(wanted):
        for subtable in gsub.LookupList.Lookup[i].SubTable:
            if hasattr(subtable, "mapping"):
                glyphs = [subtable.mapping.get(g, g) for g in glyphs]
            for first, ligatures in getattr(subtable, "ligatures", {}).items():
                for ligature in ligatures:
                    letters = [first, *ligature.Component]
                    for at in range(len(glyphs)):
                        if glyphs[at:at + len(letters)] == letters:
                            glyphs[at:at + len(letters)] = [ligature.LigGlyph]
    return glyphs


@pytest.mark.parametrize("glyph, tag, base", [
    ("a.sc", "smcp", "a"), ("A.sc", "c2sc", "A"), ("Asmall", "c2sc", "A"), ("a.ss1", "ss01", "a"), ("a.CV07", "cv07", "a"),
    ("a.swsh", "swsh", "a"), ("A.cap", "case", "A"), ("a.sc.ss01", "ss01", "a.sc"), ("a.numr", "numr", "a"),
])
def test_an_ending_says_which_feature_a_glyph_is_for(tmp_path, glyph, tag, base):
    f = font(tmp_path, [glyph] + ([base] if "." in base else []))
    assert singles(f)[tag][base] == glyph


def test_names_that_say_nothing_are_left_alone(tmp_path):
    f = font(tmp_path, ["a.wide", "a.ss21", "q1.sc", "a.sc-old"])
    assert singles(f) == {}


@pytest.mark.parametrize("glyph", ["a.sc", "A.sc"])
def test_one_set_of_small_capitals_serves_both_cases(tmp_path, glyph):
    found = singles(font(tmp_path, [glyph]))
    assert found["smcp"] == {"a": glyph} and found["c2sc"] == {"A": glyph}


def test_the_default_figures_are_the_style_without_an_ending(tmp_path):
    extra = DIGITS + [f"{d}.{s}" for d in DIGITS for s in ("tf", "osf", "tosf")]  # so the plain ones are proportional lining
    found = singles(font(tmp_path, extra))
    assert found["tnum"] == {**{d: f"{d}.tf" for d in DIGITS}, **{f"{d}.osf": f"{d}.tosf" for d in DIGITS}}
    assert found["onum"] == {**{d: f"{d}.osf" for d in DIGITS}, **{f"{d}.tf": f"{d}.tosf" for d in DIGITS}}
    assert found["lnum"] == {**{f"{d}.osf": d for d in DIGITS}, **{f"{d}.tosf": f"{d}.tf" for d in DIGITS}}


def test_a_ligature_that_does_not_look_like_its_letters_is_left_out(tmp_path):
    def narrow(f):
        f["hmtx"]["f_l"] = (500, 0)  # squeezed into one letter's width

    f = font(tmp_path, ["f_i", "f_l", "f_f", "c_t"], change=narrow)
    empty = _empty_glyph()
    empty.coordinates = empty.coordinates.copy()
    empty.coordinates.scale((1, 5))  # f_f is far too tall, like a star in an old font's slot
    empty.recalcBounds(f["glyf"])
    f["glyf"]["f_f"] = empty
    names = read_names(f)
    assert names.ligatures == {"liga": {("f", "i"): "f_i"}, "dlig": {("c", "t"): "c_t"}}
    assert sorted(names.doubtful) == ["f_f", "f_l"]


def test_stacked_accents_are_not_ligatures(tmp_path):
    f = font(tmp_path, ["brevecmb", "acutecmb", "brevecmb_acutecmb"])
    assert read_names(f).ligatures == {"liga": {}, "dlig": {}}


def test_a_monospaced_font_gets_no_standard_ligatures(tmp_path):
    assert read_names(font(tmp_path, ["f_i"])).ligatures["liga"]
    same_width = font(tmp_path, ["f_i"], change=lambda f: f["hmtx"].metrics.update({"i": (500, 0)}))
    assert not read_names(same_width).ligatures["liga"]


def test_small_capitals_win_over_ligatures(tmp_path):
    f = font(tmp_path, ["f.sc", "i.sc", "f_i"])
    apply_plan(f, plan_features(f))
    assert run(f, "fi", "liga") == ["f_i"]
    assert run(f, "fi", "smcp", "liga") == ["f.sc", "i.sc"]


def test_a_named_feature_goes_ahead_of_the_ligatures_a_font_has(tmp_path):
    fea = "feature liga { sub f i by f_i; } liga; feature calt { sub a b' by A; } calt;"
    f = font(tmp_path, ["f.sc", "i.sc", "f_i"], fea)
    apply_plan(f, plan_features(f, ["smcp"]))
    assert run(f, "fi", "smcp", "liga") == ["f.sc", "i.sc"]
    gsub = f["GSUB"].table
    calt = next(r.Feature.LookupListIndex for r in gsub.FeatureList.FeatureRecord if r.FeatureTag == "calt")
    chain = gsub.LookupList.Lookup[calt[0]].SubTable[0]
    called = chain.SubstLookupRecord[0].LookupListIndex
    assert gsub.LookupList.Lookup[called].SubTable[0].mapping == {"b": "A"}  # still calls its own rule


def test_a_finished_font_is_left_alone_unless_a_feature_is_named(tmp_path):
    f = font(tmp_path, ["a.sc", "a.ss01"], "feature ss02 { sub a by b; } ss02;")
    assert not plan_features(f).code
    assert plan_features(f, ["smcp"]).rules == {"smcp": 1}
    assert "swsh" in plan_features(f, ["swsh"]).notes[0]


def test_fractions_and_ordinals(tmp_path):
    numerals = [f"{d}.{s}" for d in DIGITS for s in ("numr", "dnom")]
    cmap = {0x2F: "slash", 0x2044: "fraction", 0xAA: "ordfeminine"}
    plan = plan_features(font(tmp_path, [*DIGITS, *numerals, "slash", "fraction", "ordfeminine"], cmap=cmap))
    assert {"frac", "numr", "dnom", "ordn"} <= set(plan.rules)
    ready_made = plan_features(font(tmp_path, [*DIGITS, "slash", "onehalf"], cmap={0x2F: "slash", 0xBD: "onehalf"}))
    assert "sub one slash two by onehalf;" in ready_made.code


def test_scan_counts_only_glyphs_nothing_reaches(tmp_path):
    f = font(tmp_path, ["a.sc", "b.sc", "a.ss01"], "feature aalt { sub a by a.ss01; } aalt; feature smcp { sub a by a.sc; } smcp;")
    assert unused_glyphs(f, read_names(f)) == {"smcp": ["b.sc"], "ss01": ["a.ss01"]}


def test_aalt_offers_the_alternates_and_not_the_glyph_itself(tmp_path):
    f = font(tmp_path, ["a.sc", "a.ss01"], "feature smcp { sub a by a.sc; } smcp; feature ss01 { sub a by a.ss01; } ss01;")
    plan = plan_aalt(f)
    assert "sub a from [a.sc a.ss01];" in plan.code
    apply_plan(f, plan)
    assert plan_aalt(f).code == "" and plan_aalt(f, replace=True).code == plan.code


def test_names_that_are_words_of_the_feature_language(tmp_path):
    f = font(tmp_path, ["mark", "mark.ss01"])
    apply_plan(f, plan_features(f))
    assert run(f, ["mark"], "ss01") == ["mark.ss01"]


def test_connect_writes_only_with_apply(tmp_path, capsys):
    path = make(tmp_path / "Probe.ttf", ["a.sc", "f_i"])
    before = path.read_bytes()
    assert main(["connect", str(path)]) == 0 and path.read_bytes() == before
    assert "--apply" in capsys.readouterr().out
    assert main(["pipeline", "--dry-run", str(path)]) == 0 and path.read_bytes() == before
    assert main(["pipeline", "-y", str(path)]) == 0
    assert tags(path) == {"aalt", "smcp", "c2sc", "liga"}


def test_a_bad_file_does_not_stop_the_run(tmp_path):
    (tmp_path / "A.ttf").write_bytes(b"not a font")
    path = make(tmp_path / "Probe.ttf", ["a.sc"])
    assert main(["pipeline", "-y", str(tmp_path)]) == 1
    assert "smcp" in tags(path)
