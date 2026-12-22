"""Apply FEA feature code to fonts."""

from __future__ import annotations

import re
from typing import List

from fontTools.ttLib import TTFont

from .gsub_merge import merge_gsub_from_fea
from .wrapper_helpers import create_gdef


def detect_feature_conflicts(font: TTFont, fea_content: str) -> List[str]:
    warnings: List[str] = []
    fea_tags = set(re.findall(r"feature\s+(\w+)\s*\{", fea_content))
    existing_tags = set()
    for table_tag in ("GSUB", "GPOS"):
        if table_tag not in font:
            continue
        table = font[table_tag].table
        if hasattr(table, "FeatureList") and table.FeatureList:
            for frec in table.FeatureList.FeatureRecord:
                existing_tags.add(frec.FeatureTag)
    conflicts = fea_tags.intersection(existing_tags)
    if conflicts:
        warnings.append(
            f"Features already in font: {', '.join(sorted(conflicts))}. "
            "New rules are added after the existing ones, which stay as they are."
        )
    return warnings


def apply_features_to_font(font: TTFont, fea_content: str) -> tuple[int, list[str]]:
    """Add the simple substitution and ligature rules in ``fea_content`` to GSUB. Rules already in the font stay.

    Returns (rules added, messages). 0 means the font needs no save.
    """
    messages: List[str] = []
    if create_gdef(font):
        messages.append("Created GDEF table (required for features)")
    added, merge_messages = merge_gsub_from_fea(font, fea_content)
    return added, messages + merge_messages
