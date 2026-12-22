"""Unpacking keeps the font's bytes, the check sees real damage, and a repeat run adds nothing."""

import os
import subprocess
import sys

import pytest
from fontTools.ttLib import TTFont

from otl.test_nothing_is_lost import KERN, make as make_font, swap_coverage_ranges, unsorted_fea, LETTERS
from test_generated_folders import ROOT, flat, listing, make, make_woff, run


def web(path, flavor, **kw):
    font = TTFont(make_font(path.with_suffix(".ttf"), **kw))
    font.flavor = flavor
    font.save(path)
    path.with_suffix(".ttf").unlink()
    return path


def test_unpacking_keeps_every_table_byte_for_byte(tmp_path):
    source = web(tmp_path / "Probe.woff", "woff", extra=["a.sc"], fea="feature smcp { sub a by a.sc; } smcp;" + KERN)
    assert run(source).returncode == 0
    old, new = TTFont(source).reader, TTFont(tmp_path / "Probe.ttf").reader
    assert set(old.keys()) == set(new.keys())
    assert [t for t in old.keys() if t != "head" and old[t] != new[t]] == []


def test_a_wrong_checksum_is_reported(tmp_path):
    path = make(tmp_path / "a.ttf")
    data = bytearray(path.read_bytes())
    entry = data.index(b"hmtx")
    data[entry + 4] ^= 0xFF
    path.write_bytes(data)
    out = flat(run(path))
    assert "questionable" in out and "checksums do not match" in out and "hmtx" in out


@pytest.mark.parametrize("flavor", ["woff", "woff2"])
def test_a_healthy_web_font_has_no_checksum_note(tmp_path, flavor):
    out = flat(run(web(tmp_path / f"Probe.{flavor}", flavor, fea=KERN)))
    assert "good" in out and "checksum" not in out


def test_an_out_of_order_coverage_is_found_and_repaired(tmp_path):
    path = make_font(tmp_path / "Probe.ttf", [f"{g}.sc" for g in LETTERS[26:]], unsorted_fea(), swap_coverage_ranges)
    assert "Recommend --repair (structure)" in flat(run(path))
    assert run(path, "--repair").returncode == 0
    assert "good" in flat(run(tmp_path / "Probe#1.ttf"))


def test_running_again_writes_nothing_new(tmp_path):
    make_woff(tmp_path / "Fam" / "a.woff")
    for command in ([], ["convert", "-2", "woff2"]):
        assert run(*command, "-r", tmp_path).returncode == 0
        after_one = listing(tmp_path)
        again = run(*command, "-r", tmp_path)
        assert again.returncode == 0 and "already there" in flat(again)
        assert listing(tmp_path) == after_one


def test_convert_sees_the_fonts_an_unpack_left_in_subfolders(tmp_path):
    source = make_woff(tmp_path / "Fam" / "a.woff")
    run("-r", tmp_path)
    source.unlink()
    assert run("convert", "-2", "woff2", "-r", tmp_path).returncode == 0
    assert (tmp_path / "Fam" / "a.woff2").exists()


def test_ct_moves_only_files_this_tool_put_there(tmp_path):
    make(tmp_path / "a.ttf")
    make(tmp_path / "Fam" / "_quarantine" / "theirs.ttf")
    (tmp_path / "Fam" / "_archive").mkdir()
    (tmp_path / "Fam" / "_archive" / "notes.txt").write_text("mine")
    result = run(tmp_path, "-r", "-ct")
    assert result.returncode == 0 and "Skipped 1 font" in flat(result)
    assert {"Fam/_quarantine/theirs.ttf", "Fam/_archive/notes.txt"} <= set(listing(tmp_path))


@pytest.mark.parametrize("flag", ["-c", "-ct"])
def test_o_with_c_or_ct_is_refused(tmp_path, flag):
    make(tmp_path / "a.ttf")
    result = run(tmp_path, "-o", tmp_path / "out", flag)
    assert result.returncode == 2 and "cannot be combined" in flat(result)
    assert listing(tmp_path) == ["a.ttf"]


def test_a_mistyped_path_is_named(tmp_path):
    make(tmp_path / "a.ttf")
    for command in ([], ["features", "scan"]):
        assert "no such file or folder" in flat(run(*command, "nope_here", tmp_path))


def test_ttx_works_without_a_ttx_command_on_the_path(tmp_path):
    make(tmp_path / "a.ttf")
    result = subprocess.run(
        [sys.executable, "-m", "fontcatalyst", "ttx", str(tmp_path)],
        capture_output=True, text=True, cwd=ROOT, env={**os.environ, "PATH": "/usr/bin:/bin"},
    )
    assert result.returncode == 0 and (tmp_path / "a.ttx").exists()
