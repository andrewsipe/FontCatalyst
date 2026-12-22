"""fontcatalyst features: look at, build and check OpenType features."""

from __future__ import annotations

import argparse
import re
from typing import List, Optional

import FontCore.core_console_styles as cs
from FontCore.core_cli_help import (
    RichHelp,
    docs_section,
    examples_section,
    exit_status_section,
    notes_section,
    safety_panel,
)

from fontcatalyst.opentype import commands
from fontcatalyst.opentype.utils import collect_font_files_flow


DOCS_HINT = "https://andrewsipe.github.io/FontCatalyst/"

EXIT_CODES = {
    "0": "finished with no errors",
    "1": "no fonts found, a font could not be processed, or a font has layout errors",
}

# command -> (panel text, panel rows, examples, notes)
HELP = {
    "scan": (
        "Lists the features in each font, the glyphs no feature uses, and what the other commands could add. "
        "Fonts are not changed.",
        (("Fonts changed", "never"), ("Name the unused glyphs", "-v")),
        [("fontcatalyst features scan fonts/ -r", "look at a folder")],
        ["Unused glyphs are found by name, such as a.sc or one.tf. Glyphs with other names are not listed."],
    ),
    "wrap": (
        "Overwrites your fonts. Adds the OpenType tables a font lacks, copies kerning from the old kern table to GPOS, "
        "and marks combining accents.",
        (("Preview only", "--dry-run"), ("Keep the originals", "--backup")),
        [("fontcatalyst features wrap fonts/ -r --dry-run", "show what would change"),
         ("fontcatalyst features wrap fonts/ -r --backup", "back up to backups/, then wrap")],
        ["Kerning is copied only when GPOS is empty. Nothing already in the font is changed."],
    ),
    "connect": (
        "Builds features from glyph names. Fonts change only with --apply.",
        (("Preview", "default"), ("Write into fonts", "--apply"), ("Keep the originals", "--backup")),
        [("fontcatalyst features connect fonts/ -r", "see what it would build"),
         ("fontcatalyst features connect fonts/ -r --apply --backup", "build it, backing up first"),
         ("fontcatalyst features connect Family.otf --add smcp,c2sc", "add two features to a finished font")],
        ["A font with no features gets every feature its glyph names allow.",
         "A font that has features is left alone unless you name the ones to add with --add. Its own rules never change.",
         "An fi or fl glyph is switched on only when it looks like its letters. The ones left out are named."],
    ),
    "aalt": (
        "Builds an aalt feature that lists every alternate the other features offer. Fonts change only with --apply.",
        (("Preview", "default"), ("Write into fonts", "--apply"), ("Replace the one it has", "--force")),
        [("fontcatalyst features aalt fonts/ -r --apply --backup", "add aalt to every font that lacks it")],
        ["Fonts built by connect already have one."],
    ),
    "sort": (
        "Overwrites your fonts. Puts the GSUB, GPOS and GDEF Coverage tables in glyph order. "
        "Fonts that are already in order are left alone.",
        (("Preview only", "--dry-run"), ("Keep the originals", "--backup")),
        [("fontcatalyst features sort fonts/ -r --dry-run", "list the fonts that need it"),
         ("fontcatalyst features sort fonts/ -r --backup -y", "sort them, backing up first")],
        ["`fontcatalyst PATH --repair` applies the same sort as part of its structural repair."],
    ),
    "verify": (
        "Checks the layout tables for broken rules. Fonts are not changed.",
        (("Fonts changed", "never"), ("Count warnings as errors", "--strict")),
        [("fontcatalyst features verify fonts/ -r", "check a folder"),
         ("fontcatalyst features verify fonts/ -r --strict", "fail on warnings too")],
        ["Fonts with nothing to report are not listed. Add -v to see them."],
    ),
    "pipeline": (
        "Overwrites your fonts. Runs wrap, connect and sort on each font, checks it, and saves it once.",
        (("Preview only", "--dry-run"), ("Keep the originals", "--backup"), ("Leave a step out", "--no-wrap, --no-connect, --no-sort")),
        [("fontcatalyst features pipeline fonts/ -r --dry-run", "show what would change"),
         ("fontcatalyst features pipeline fonts/ -r --backup -y", "do it, backing up first")],
        ["Features are built only for fonts that have none.",
         "A font is not saved if the changes would break its layout tables or lose a feature."],
    ),
}

SUMMARY = {
    "scan": "list features, unused glyphs and what could be added",
    "wrap": "add missing OpenType tables and copy old kerning",
    "connect": "build features from glyph names",
    "aalt": "build an aalt feature from the others",
    "sort": "put Coverage tables in glyph order",
    "verify": "check the layout tables",
    "pipeline": "wrap, connect and sort in one go",
}
PROG = "fontcatalyst features"


def _command_help(command: str) -> dict:
    panel, rows, examples, notes = HELP[command]
    return dict(
        action=RichHelp,
        console=cs.get_console(),
        help="show this help message and exit",
        panel=safety_panel(panel, rows),
        inline=None,
        footer=[
            examples_section(examples),
            notes_section(notes),
            exit_status_section(EXIT_CODES),
            docs_section(DOCS_HINT),
        ],
    )


def _tags(text: str) -> List[str]:
    tags = [t.strip() for t in text.split(",") if t.strip()]
    for tag in tags:
        if not re.fullmatch(r"[A-Za-z0-9]{4}", tag):
            raise argparse.ArgumentTypeError(f"{tag!r} is not a feature tag. Tags have four characters, such as smcp")
    return tags


def _add_command(sub, command: str) -> None:
    p = sub.add_parser(command, help=SUMMARY[command], add_help=False, allow_abbrev=False,
                       prog=f"{PROG} {command}", description=HELP[command][0])
    g_in = p.add_argument_group("input")
    g_in.add_argument("paths", nargs="+", metavar="PATH", help="font files or folders")
    g_in.add_argument("-r", "--recursive", action="store_true", help="include subfolders")
    if command not in ("sort", "wrap", "scan"):
        g_cmd = p.add_argument_group(f"{command} options")
    if command == "connect":
        g_cmd.add_argument("--add", type=_tags, default=[], metavar="TAGS",
                           help="add only these features, such as smcp,c2sc, also to fonts that have features")
    if command in ("connect", "aalt"):
        g_cmd.add_argument("--apply", action="store_true", help="write the result into the fonts")
    if command == "aalt":
        g_cmd.add_argument("--force", action="store_true", help="replace an aalt feature the font already has")
    if command == "verify":
        g_cmd.add_argument("--strict", action="store_true", help="count warnings as errors")
    if command == "pipeline":
        for step in ("wrap", "connect", "sort"):
            g_cmd.add_argument(f"--no-{step}", action="store_true", help=f"leave out the {step} step")
    g_run = p.add_argument_group("run")
    if command not in ("scan", "verify"):
        g_run.add_argument("-n", "--dry-run", action="store_true", help="preview only; change nothing")
        g_run.add_argument("-y", "--yes", action="store_true", help="skip the confirmation")
        g_run.add_argument("--backup", action="store_true",
                           help="copy fonts to backups/ before changing them (later runs leave that folder alone)")
    g_run.add_argument("-v", "--verbose", action="store_true",
                       help="show the feature code" if command in ("connect", "aalt", "pipeline") else "show more detail")
    p.add_argument_group("general").add_argument("-h", "--help", **_command_help(command))


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog=PROG,
        description="Look at, build and check a font's OpenType features.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
examples:
  %(prog)s scan ./MyFamily -r
  %(prog)s connect ./MyFamily -r
  %(prog)s connect ./MyFamily -r --apply --backup
  %(prog)s verify ./MyFamily -r
  %(prog)s pipeline ./MyFamily -r --dry-run
""",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for command in SUMMARY:
        _add_command(sub, command)
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    fonts = collect_font_files_flow(args.paths, recursive=args.recursive)
    if not fonts:
        cs.StatusIndicator("error").add_message("No font files found").emit()
        return 1
    return {"scan": commands.scan, "verify": commands.verify}.get(args.command, commands.change_fonts)(args, fonts)
