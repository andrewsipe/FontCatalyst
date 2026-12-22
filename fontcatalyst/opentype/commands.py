"""The features commands. ``scan`` and ``verify`` only read. The rest change fonts, all through ``change_fonts``."""

from __future__ import annotations

import io
from typing import List

import FontCore.core_console_styles as cs
from fontTools.ttLib import TTFont

from .coverage import open_font_noting_unsorted, sort_coverage_tables_in_font
from .features import apply_plan, installed, plan_aalt, plan_features, unused_glyphs
from .naming import read_names
from .structure_checks import find_structure_notes
from .utils import atomic_ttfont_save, backup_font, check_nothing_lost
from .wrapper import wrap_font

STEPS = {"wrap": ["wrap"], "connect": ["connect"], "aalt": ["aalt"], "sort": ["sort"], "pipeline": ["wrap", "connect", "sort"]}


def _line(kind: str, text: str, *, dry: bool = False) -> None:
    ind = cs.StatusIndicator(kind, dry_run=True) if dry else cs.StatusIndicator(kind)
    ind.add_message(text).emit()


def _counts(rules: dict) -> str:
    return ", ".join(f"{tag} ({n})" for tag, n in rules.items())


def _reload(font: TTFont) -> TTFont:
    """Save to memory and read back, so the checks see the font as it will be written."""
    buffer = io.BytesIO()
    font.save(buffer)
    font.close()
    buffer.seek(0)
    return TTFont(buffer, lazy=False)


def _agreed(args, name: str) -> bool:
    if args.yes:
        return True
    try:
        answer = input(f"  Save {name}? [y/N/a=all yes]: ").strip().lower()
    except EOFError:
        return False
    except KeyboardInterrupt:
        raise SystemExit("\nStopped. Fonts already saved stay saved.") from None
    args.yes = answer in ("a", "all")
    return args.yes or answer in ("y", "yes")


def _change(args, steps: List[str], path, dry: bool) -> str:
    """Run the steps on one font in memory, check it, and save it. Returns "saved", "unchanged" or "failed"."""
    font, was_unsorted = open_font_noting_unsorted(path)
    changes: List[str] = []
    try:
        before = sum(n.severity == "error" for n in find_structure_notes(font))
        if "wrap" in steps:
            done, problems = wrap_font(font)
            for text in problems:
                _line("warning", f"wrap: {text}")
            for text in done:
                _line("success", f"wrap: {text}", dry=dry)
            if done:
                changes.append("wrap")
        for step in ("connect", "aalt"):
            if step not in steps:
                continue
            replace = step == "aalt" and args.force
            plan = plan_aalt(font, replace) if step == "aalt" else plan_features(font, getattr(args, "add", ()))
            for text in plan.notes if plan.code or args.command != "pipeline" else ():
                _line("info", f"{step}: {text}")
            if plan.code:
                if args.verbose:
                    cs.get_console().print(plan.code, markup=False, highlight=False, soft_wrap=True)
                apply_plan(font, plan, replace)
                changes.append(step)
                _line("success", f"{step}: {_counts(plan.rules)}", dry=dry)
        if changes:
            font = _reload(font)
        _, moved = sort_coverage_tables_in_font(font, verbose=args.verbose and "sort" in steps)
        if was_unsorted and not moved:
            moved = 1  # out of order in the file, repaired on load: saving writes it sorted
        if moved and "sort" in steps:
            changes.append("sort")
            _line("success", f"sort: {moved} Coverage table(s)", dry=dry)

        notes = find_structure_notes(font)
        errors = [n for n in notes if n.severity == "error"]
        for note in errors:
            _line("error", note.message)
        args.warned += any(n.severity == "warning" for n in notes)
        if not changes:
            _line("unchanged", "nothing to change")
            return "failed" if errors else "unchanged"
        if len(errors) > before:
            _line("error", "not saved: the changes would break the layout tables")
            return "failed"
        check_nothing_lost(font, path)
        if dry:
            _line("preview", f"would save ({', '.join(changes)})", dry=True)
        elif not _agreed(args, path.name):
            _line("skipped", "not saved")
            return "unchanged"
        else:
            if args.backup:
                backup_font(path)
            atomic_ttfont_save(font, path)
            _line("saved", f"saved ({', '.join(changes)})")
        return "failed" if errors else "saved"
    finally:
        font.close()


def change_fonts(args, fonts) -> int:
    steps = [s for s in STEPS[args.command] if not getattr(args, f"no_{s}", False)]
    needs_apply = not getattr(args, "apply", True)
    dry = args.dry_run or needs_apply
    args.warned = 0
    tally = {"saved": 0, "unchanged": 0, "failed": 0}
    for i, path in enumerate(fonts, 1):
        cs.emit("")
        _line("parsing", f"[{i}/{len(fonts)}] {path.name}")
        try:
            tally[_change(args, steps, path, dry)] += 1
        except Exception as e:  # one bad font must not stop the run
            _line("error", f"{path.name}: {e}")
            tally["failed"] += 1

    cs.emit("")
    cs.StatusIndicator("success").add_message("Preview complete" if dry else "Done").with_summary_block(
        updated=tally["saved"], unchanged=tally["unchanged"], errors=tally["failed"]
    ).emit()
    if needs_apply and tally["saved"]:
        _line("info", "No font was changed. Run again with --apply to write this, and add --backup to keep the originals")
    if args.warned:
        _line("info", f"{args.warned} font(s) have layout warnings. `fontcatalyst features verify` lists them")
    return 1 if tally["failed"] else 0


def _read(fonts, report) -> int:
    """``report(font, path)`` for every font. One that cannot be read is named, and the rest carry on."""
    unread = 0
    for path in fonts:
        try:
            with TTFont(path, lazy=False) as font:
                report(font, path)
        except Exception as e:
            _line("error", f"{path.name}: {e}")
            unread += 1
    if unread:
        _line("error", f"{unread} font(s) could not be read")
    return unread


def scan(args, fonts) -> int:
    ready, spare = [], []

    def report(font, path):
        cs.emit("")
        _line("parsing", f"{path.name} ({len(font.getGlyphOrder())} glyphs)")
        for table in ("GSUB", "GPOS"):
            cs.emit(f"    {table}  {' '.join(sorted(installed(font, table))) or 'no features'}")
        if installed(font):
            unused = unused_glyphs(font, read_names(font))
            if unused:
                spare.append(path)
                _line("info", f"glyphs no feature uses: {_counts({t: len(g) for t, g in unused.items()})}")
                if args.verbose:
                    for tag, glyphs in unused.items():
                        cs.emit(f"      {tag}: {' '.join(glyphs)}")
        else:
            plan = plan_features(font)
            if plan.rules:
                ready.append(path)
                _line("info", f"connect can build: {_counts(plan.rules)}")
            for text in plan.notes:
                _line("info", text)
        for note in find_structure_notes(font):
            if note.severity != "info" or args.verbose:
                _line(note.severity, note.message)
        for text in wrap_font(font)[0]:  # last, because it changes the font in memory
            _line("info", f"wrap would {text}")

    unread = _read(fonts, report)
    cs.emit("")
    _line("success", f"Scanned {len(fonts) - unread} font(s)")
    if ready:
        _line("info", f"{len(ready)} have no features yet. `fontcatalyst features connect` can build them")
    if spare:
        _line("info", f"{len(spare)} have glyphs no feature uses. Add a feature by name: "
                      "`fontcatalyst features connect --add smcp`")
    return 1 if unread else 0


def verify(args, fonts) -> int:
    failed = []

    def report(font, path):
        notes = find_structure_notes(font)
        shown = [n for n in notes if n.severity != "info" or args.verbose]
        if shown or args.verbose:
            _line("parsing", path.name)
        for note in shown:
            _line(note.severity, note.message)
        if any(n.severity == "error" or (args.strict and n.severity == "warning") for n in notes):
            failed.append(path)

    unread = _read(fonts, report)
    cs.emit("")
    if failed:
        _line("error", f"{len(failed)} of {len(fonts)} font(s) failed")
    elif not unread:
        _line("success", f"{len(fonts)} font(s) passed")
    return 1 if failed or unread else 0
