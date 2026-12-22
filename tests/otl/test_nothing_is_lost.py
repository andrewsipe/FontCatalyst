"""The features commands only add to a font. Every feature, language and glyph class it had is still there after."""

from __future__ import annotations

import copy

import pytest
from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
from fontTools.fontBuilder import FontBuilder
from fontTools.ttLib import TTFont, newTable
from fontTools.ttLib.tables._k_e_r_n import KernTable_format_0

from fontcatalyst.opentype.cli import main
from fontcatalyst.opentype.utils import atomic_ttfont_save, layout_inventory
from otl.conftest import _empty_glyph

LETTERS = [chr(c) for c in range(65, 91)] + [chr(c) for c in range(97, 123)]
MARK = "markClass acutecomb <anchor 100 500> @T; feature mark { pos base a <anchor 200 500> mark @T; } mark;"
KERN = "feature kern { pos A V -80; } kern;"


def make(path, extra=(), fea="", change=None):
    order = [".notdef", *LETTERS, *extra]
    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder(order)
    cmap = {ord(g): g for g in LETTERS}
    if "acutecomb" in extra:
        cmap[0x301] = "acutecomb"
    fb.setupCharacterMap(cmap)
    fb.setupGlyf({g: _empty_glyph() for g in order})
    fb.setupHorizontalMetrics({g: (300 if g == "i" else 500 * (g.count("_") + 1), 0) for g in order})
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({"familyName": "Probe", "styleName": "Regular"})
    fb.setupOS2()
    fb.setupPost()
    if fea:
        addOpenTypeFeaturesFromString(fb.font, fea)
    if change:
        change(fb.font)
    path.parent.mkdir(parents=True, exist_ok=True)
    fb.save(path)
    return path


def drop_gdef(font):
    if "GDEF" in font:
        del font["GDEF"]


def add_old_kern(font):
    table = KernTable_format_0(False)
    table.version, table.coverage, table.kernTable = 0, 1, {("A", "V"): -80}
    font["kern"] = newTable("kern")
    font["kern"].version, font["kern"].kernTables = 0, [table]


def tags(path, table="GSUB"):
    return {item[3] for item in layout_inventory(TTFont(path)) if item[0] == table}


def test_added_features_keep_the_ones_a_font_has(tmp_path):
    fea = "feature onum { sub A by B; } onum; feature calt { sub b a' by a.x; } calt;" + KERN
    path = make(tmp_path / "Probe.ttf", ["a.sc", "a.x", "f_i"], fea, drop_gdef)
    assert main(["pipeline", "-y", str(path)]) == 0
    assert tags(path) == {"onum", "calt"}  # finished work: wrapped, but no feature it did not ask for
    assert main(["connect", "--add", "smcp,liga", "--apply", "-y", str(path)]) == 0
    assert tags(path) == {"onum", "calt", "smcp", "liga"} and tags(path, "GPOS") == {"kern"}


def test_old_kerning_is_not_copied_over_existing_gpos_rules(tmp_path):
    def change(font):
        add_old_kern(font)
        drop_gdef(font)

    path = make(tmp_path / "Probe.ttf", ["acutecomb"], MARK, change)
    main(["wrap", "-y", str(path)])
    assert tags(path, "GPOS") == {"mark"} and "kern" in TTFont(path)


def test_old_kerning_is_copied_into_a_font_without_gpos(tmp_path):
    path = make(tmp_path / "Probe.ttf", change=add_old_kern)
    assert main(["wrap", "-y", str(path)]) == 0
    assert tags(path, "GPOS") == {"kern"}


def test_wrap_keeps_the_glyph_classes_a_font_has(tmp_path):
    path = make(tmp_path / "Probe.ttf", ["acutecomb"], MARK)  # no GSUB, so wrap has work
    before = dict(TTFont(path)["GDEF"].table.GlyphClassDef.classDefs)
    assert before and main(["wrap", "-y", str(path)]) == 0
    assert TTFont(path)["GDEF"].table.GlyphClassDef.classDefs == before


def test_wrap_marks_accents_and_not_a_trademark(tmp_path):
    path = make(tmp_path / "Probe.ttf", ["acutecomb", "acutecomb.case", "trademark", "check.mark"])
    assert main(["wrap", "-y", str(path)]) == 0
    classes = TTFont(path)["GDEF"].table.GlyphClassDef.classDefs
    assert {g for g, c in classes.items() if c == 3} == {"acutecomb", "acutecomb.case"}


def test_connect_reaches_every_listing_of_a_feature(tmp_path):
    def split(font):  # DFLT uses the first listing, latn a second one
        gsub = font["GSUB"].table
        gsub.FeatureList.FeatureRecord.append(copy.deepcopy(gsub.FeatureList.FeatureRecord[0]))
        for script in gsub.ScriptList.ScriptRecord:
            if script.ScriptTag == "latn":
                script.Script.DefaultLangSys.FeatureIndex = [1]

    fea = "languagesystem DFLT dflt; languagesystem latn dflt; feature smcp { sub a by a.sc; } smcp;"
    path = make(tmp_path / "Probe.ttf", ["a.sc", "b.sc"], fea, split)
    assert main(["connect", "--add", "smcp", "--apply", "-y", str(path)]) == 0
    gsub = TTFont(path)["GSUB"].table
    for record in gsub.FeatureList.FeatureRecord:
        rules = {}
        for i in record.Feature.LookupListIndex:
            rules.update(gsub.LookupList.Lookup[i].SubTable[0].mapping)
        assert rules == {"a": "a.sc", "b": "b.sc"}


def test_rules_in_extension_lookups_count_as_installed(tmp_path):
    fea = (
        "feature smcp { lookup S useExtension { sub a by a.sc; } S; } smcp;"
        "feature liga { lookup L useExtension { sub f i by f_i; } L; } liga;" + KERN
    )
    path = make(tmp_path / "Probe.ttf", ["a.sc", "f_i"], fea)
    before = path.read_bytes()
    assert TTFont(path)["GSUB"].table.LookupList.Lookup[0].LookupType == 7
    assert main(["verify", str(path)]) == 0
    assert main(["connect", "--add", "smcp,liga", "--apply", "-y", str(path)]) == 0
    assert path.read_bytes() == before  # nothing was missing, so nothing was written


@pytest.mark.parametrize("command", [["connect", "--apply", "--add", "smcp"], ["pipeline"]])
def test_nothing_is_saved_when_the_fonts_own_rule_wins(tmp_path, command):
    path = make(tmp_path / "Probe.ttf", ["a.sc", "a.own"], "feature smcp { sub a by a.own; } smcp; table GDEF { GlyphClassDef [A-Z a-z], , , ; } GDEF;" + KERN)
    before = path.read_bytes()
    main([*command, "-y", str(path)])
    assert path.read_bytes() == before


def test_a_save_that_would_lose_a_feature_is_refused(tmp_path):
    path = make(tmp_path / "Probe.ttf", ["a.sc"], "feature smcp { sub a by a.sc; } smcp;" + KERN)
    before = path.read_bytes()
    font = TTFont(path)
    del font["GPOS"]
    with pytest.raises(RuntimeError, match="would lose kern"):
        atomic_ttfont_save(font, path)
    assert path.read_bytes() == before and [p.name for p in tmp_path.iterdir()] == ["Probe.ttf"]


def test_a_second_run_leaves_the_backups_alone(tmp_path):
    path = make(tmp_path / "Probe.ttf", ["a.sc"], KERN)
    original = path.read_bytes()
    for _ in range(2):
        assert main(["pipeline", "-r", "--backup", "-y", str(tmp_path)]) == 0
    assert (tmp_path / "backups" / "Probe_001.ttf").read_bytes() == original
    assert not (tmp_path / "backups" / "backups").exists()


@pytest.mark.parametrize("command", [["scan"], ["verify", "-v"]])
def test_one_unreadable_font_does_not_stop_the_others(tmp_path, capsys, command):
    make(tmp_path / "A.ttf", fea=KERN)
    (tmp_path / "B.ttf").write_bytes(b"not a font")
    make(tmp_path / "C.ttf", fea=KERN)
    assert main([*command, str(tmp_path)]) == 1
    out = " ".join(capsys.readouterr().out.split())
    assert "B.ttf" in out and "C.ttf" in out and "1 font(s) could not be read" in out


def test_an_out_of_order_coverage_that_fonttools_repairs_is_noticed(tmp_path, capsys):
    path = make(tmp_path / "Probe.ttf", [f"{g}.sc" for g in LETTERS[26:]], unsorted_fea(), swap_coverage_ranges)
    assert main(["sort", "--dry-run", str(path)]) == 0
    assert "sort: 1 Coverage table(s)" in " ".join(capsys.readouterr().out.split())


def unsorted_fea():
    rules = " ".join(f"sub {g} by {g}.sc;" for g in LETTERS[26:] if g not in "mno")
    return f"feature smcp {{ {rules} }} smcp;"


def swap_coverage_ranges(font):
    """Write a Coverage whose two glyph ranges are in the wrong order, as some old tools do."""
    import struct

    from fontTools.ttLib.tables.DefaultTable import DefaultTable

    data = bytearray(font.getTableData("GSUB"))
    at = -1
    while True:
        at = data.find(b"\x00\x02\x00\x02", at + 1)
        assert at >= 0
        first, second = data[at + 4:at + 10], data[at + 10:at + 16]
        start, end, index = struct.unpack(">HHH", first)
        if index == 0 and struct.unpack(">HHH", second)[2] == end - start + 1:
            break
    data[at + 4:at + 16] = second + first
    font["GSUB"] = DefaultTable("GSUB")
    font["GSUB"].data = bytes(data)
