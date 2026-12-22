"""Plan and run the wrap step: add the OpenType tables a font lacks, and fill them from what the font already holds.

Wrap only adds. Rules, features and glyph classes that are already in the font stay as they are.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Tuple

from fontTools.ttLib import TTFont

from .detection import UnifiedGlyphDetector
from .feature_extraction import ExistingSubstitutionExtractor
from .validation import FontValidator
from .wrapper_helpers import (
    add_gdef_data,
    apply_feature_text,
    build_kern_feature_text,
    create_cmap,
    detect_mark_glyphs,
    ensure_otl_scaffolding,
)


@dataclass
class WrapperPlan:
    """What the wrap step will do to one font."""

    needs_cmap: bool = False
    needs_gdef: bool = False
    needs_gsub: bool = False
    needs_gpos: bool = False
    kern_pair_count: int = 0  # old `kern` pairs to copy into GPOS
    liga_ligatures: List[Tuple[List[str], str]] = field(default_factory=list)  # (components, ligature glyph) to add
    mark_count: int = 0
    caret_ligatures: List[Tuple[List[str], str]] = field(default_factory=list)

    def has_work(self) -> bool:
        return bool(self.summarize())

    def summarize(self) -> str:
        """One line per action, or an empty string when there is nothing to do."""
        actions = []
        if self.needs_cmap:
            actions.append("Create Unicode cmap from glyph names")
        for needed, table in ((self.needs_gdef, "GDEF"), (self.needs_gsub, "GSUB"), (self.needs_gpos, "GPOS")):
            if needed:
                actions.append(f"Create {table} table")
        if self.kern_pair_count:
            actions.append(f"Migrate {self.kern_pair_count} kern pairs → GPOS")
        if self.liga_ligatures:
            actions.append(f"Add {len(self.liga_ligatures)} ligatures to liga")
        details = []
        if self.mark_count:
            details.append(f"{self.mark_count} marks")
        if self.caret_ligatures:
            details.append(f"{len(self.caret_ligatures)} lig carets")
        if details:
            actions.append(f"Enrich GDEF ({', '.join(details)})")
        return "\n".join(f"• {action}" for action in actions)


def create_plan(font: TTFont, validator: FontValidator) -> WrapperPlan:
    state = validator.state
    plan = WrapperPlan(
        needs_cmap=not state.has_unicode_cmap,
        needs_gdef=not state.has_gdef,
        needs_gsub=not state.has_gsub,
        needs_gpos=not state.has_gpos,
    )
    if not state.can_enrich():
        return plan

    # feaLib replaces the whole GPOS table, so the old kern table is only copied into a GPOS with nothing in it
    if state.gpos_lookup_count == 0:
        plan.kern_pair_count = state.kern_pair_count

    ligatures = UnifiedGlyphDetector(font).get_features()["liga"]
    existing = ExistingSubstitutionExtractor(font).extract_all()["ligatures"]
    plan.liga_ligatures = [lig for lig in ligatures if tuple(lig[0]) not in existing]
    if not state.gdef_has_classes:
        plan.mark_count = len(detect_mark_glyphs(font))
    if not state.gdef_has_carets:
        plan.caret_ligatures = ligatures
    return plan


def execute_plan(font: TTFont, plan: WrapperPlan) -> Tuple[bool, List[str]]:
    """Apply the plan in memory. Returns (changed, problems); a problem is a step that could not be done."""
    from .gsub_merge import merge_ligature_substitutions  # gsub_merge imports the helpers this module uses

    changed = False
    problems: List[str] = []

    if plan.needs_cmap:
        added, messages = create_cmap(font)
        changed |= added
        if not added:
            problems += messages

    changed |= ensure_otl_scaffolding(font)

    if plan.kern_pair_count:
        ok, message = apply_feature_text(font, build_kern_feature_text(font) or "")
        changed |= ok
        if not ok:
            problems.append(f"The old kern table was not copied to GPOS: {message or 'no usable pairs'}")

    if plan.liga_ligatures:
        pairs = [(tuple(components), glyph) for components, glyph in plan.liga_ligatures]
        changed |= merge_ligature_substitutions(font, "liga", pairs) > 0

    if plan.mark_count or plan.caret_ligatures:
        changed |= add_gdef_data(font, classes=plan.mark_count > 0, ligatures=plan.caret_ligatures or plan.liga_ligatures)

    return changed, problems
