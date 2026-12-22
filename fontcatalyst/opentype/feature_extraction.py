"""Read the single and ligature substitutions a font already has, so they are not added twice."""

from typing import Dict, Set

from fontTools.ttLib import TTFont

from .structure_checks import _real_type, _subtables


class ExistingSubstitutionExtractor:
    """Extract existing substitutions to avoid duplicates."""

    def __init__(self, font: TTFont):
        self.font = font

    def extract_all(self) -> Dict[str, Set]:
        """
        Extract all existing substitutions by type.

        Returns:
            {
                'ligatures': set of component tuples,
                'single': set of (input, output) tuples,
            }
        """
        result = {
            "ligatures": set(),
            "single": set(),
        }

        if "GSUB" not in self.font:
            return result

        gsub = self.font["GSUB"].table
        if not hasattr(gsub, "LookupList") or not gsub.LookupList:
            return result

        for lookup in gsub.LookupList.Lookup:
            if _real_type("GSUB", lookup) == 1:  # Single substitution
                for subtable in _subtables(lookup):
                    if hasattr(subtable, "mapping"):
                        for inp, out in subtable.mapping.items():
                            result["single"].add((inp, out))

            elif _real_type("GSUB", lookup) == 4:  # Ligature substitution
                for subtable in _subtables(lookup):
                    if hasattr(subtable, "ligatures"):
                        for first_glyph, lig_list in subtable.ligatures.items():
                            for lig in lig_list:
                                components = tuple([first_glyph] + list(lig.Component))
                                result["ligatures"].add(components)

        return result
