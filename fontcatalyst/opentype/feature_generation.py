"""
Feature code generation from detected glyph patterns.

Generate .fea (Feature File) code from detected glyph naming patterns.
"""

from typing import List, Optional, Tuple

from fontTools.ttLib import TTFont


class FeatureCodeGenerator:
    """Generate .fea code from detected glyph patterns."""

    @staticmethod
    def generate_ligature_feature(
        feature_tag: str, ligatures: List[Tuple[List[str], str]]
    ) -> str:
        """Generate a ligature feature (liga, dlig)."""
        if not ligatures:
            return ""

        lines = [f"feature {feature_tag} {{"]
        for components, lig_glyph in ligatures:
            lines.append(f"  sub {' '.join(components)} by {lig_glyph};")
        lines.append(f"}} {feature_tag};")
        return "\n".join(lines)

    @staticmethod
    def generate_substitution_feature(
        feature_tag: str, substitutions: List[Tuple[str, str]]
    ) -> str:
        """Generate a simple one-to-one substitution feature."""
        if not substitutions:
            return ""

        lines = [f"feature {feature_tag} {{"]
        for base_glyph, variant_glyph in substitutions:
            lines.append(f"  sub {base_glyph} by {variant_glyph};")
        lines.append(f"}} {feature_tag};")

        return "\n".join(lines)

    @staticmethod
    def generate_frac_feature(
        numerators: List[Tuple[str, str]],
        denominators: List[Tuple[str, str]],
        font: TTFont,
    ) -> str:
        """Generate frac (fractions) feature code."""
        if not numerators and not denominators:
            return ""

        # Find fraction slash glyph
        glyph_order = set(font.getGlyphOrder())
        slash_glyph = None
        for name in ["fraction", "fraction_slash", "slash", "fractionbar"]:
            if name in glyph_order:
                slash_glyph = name
                break

        if not slash_glyph:
            # Try to find any slash-like glyph
            for glyph in glyph_order:
                if "slash" in glyph.lower() or "fraction" in glyph.lower():
                    slash_glyph = glyph
                    break

        lines = ["feature frac {"]
        lines.append("  # Fractions - automatic fraction formatting")

        # Build numerator/denominator mappings
        num_map = {base: variant for base, variant in numerators}
        dnom_map = {base: variant for base, variant in denominators}

        # Generate substitution rules for fraction patterns
        if slash_glyph and (num_map or dnom_map):
            # Handle numerators with slash
            if num_map:
                num_bases = list(num_map.keys())
                lines.append("  # Substitute numbers before slash with numerators")
                lines.append(
                    f"  sub [{' '.join(num_bases)}] {slash_glyph}' by {slash_glyph};"
                )
                for base in num_bases:
                    lines.append(f"  sub {base}' {slash_glyph} by {num_map[base]};")

            # Handle denominators with slash
            if dnom_map:
                dnom_bases = list(dnom_map.keys())
                lines.append("  # Substitute numbers after slash with denominators")
                for base in dnom_bases:
                    lines.append(f"  sub {slash_glyph} {base}' by {dnom_map[base]};")
        else:
            # Simple substitutions if no slash found or only one type exists
            for base, variant in numerators:
                lines.append(f"  sub {base} by {variant};")
            for base, variant in denominators:
                lines.append(f"  sub {base} by {variant};")

        lines.append("} frac;")
        return "\n".join(lines)

    @staticmethod
    def generate_ordn_feature(
        substitutions: List[Tuple[str, str]], font: Optional[TTFont] = None
    ) -> str:
        """Generate ordn (ordinals) feature code with contextual substitution."""
        if not substitutions:
            return ""

        lines = ["feature ordn {"]
        lines.append("  # Ordinals - contextual substitution after numbers")
        lines.append("  # 1st, 2nd, 3rd, 4th, etc.")

        # Build glyph classes for numbers - validate they exist in font
        if font:
            glyph_order = set(font.getGlyphOrder())
            # Try common number glyph names (with and without suffixes)
            base_numbers = [
                "zero",
                "one",
                "two",
                "three",
                "four",
                "five",
                "six",
                "seven",
                "eight",
                "nine",
            ]
            number_glyphs = []
            # Check base names first
            for num_name in base_numbers:
                if num_name in glyph_order:
                    number_glyphs.append(num_name)
                else:
                    # Try with common suffixes
                    for suffix in [".oldstyle", ".lining", ".onum", ".lnum"]:
                        candidate = num_name + suffix
                        if candidate in glyph_order:
                            number_glyphs.append(candidate)
                            break
        else:
            # Fallback to hardcoded list if no font provided
            number_glyphs = [
                "zero",
                "one",
                "two",
                "three",
                "four",
                "five",
                "six",
                "seven",
                "eight",
                "nine",
            ]

        if not number_glyphs:
            # No number glyphs found, use simple substitution
            for base, variant in substitutions:
                lines.append(f"  sub {base} by {variant};")
        else:
            # Contextual substitution: number followed by ordinal letter
            for base, variant in substitutions:
                # Common ordinal patterns: a (1st), o (2nd), n (3rd), h (4th)
                if base.lower() in ["a", "o", "n", "h", "r", "t", "s"]:
                    lines.append(
                        f"  sub [{' '.join(number_glyphs)}] {base}' by {variant};"
                    )

        lines.append("} ordn;")
        return "\n".join(lines)

    @staticmethod
    def generate_case_feature(
        substitutions: List[Tuple[str, str]], font: Optional[TTFont] = None
    ) -> str:
        """Generate case (case-sensitive forms) feature code with contextual substitution."""
        if not substitutions:
            return ""

        lines = ["feature case {"]
        lines.append(
            "  # Case-Sensitive Forms - substitutes when preceded by uppercase"
        )

        # Build uppercase glyph class - detect from font if available
        if font:
            glyph_order = set(font.getGlyphOrder())
            best_cmap = font.getBestCmap() or {}
            # Find uppercase letters using Unicode mapping
            uppercase = []
            for cp in range(0x0041, 0x005B):  # A-Z
                if cp in best_cmap:
                    glyph_name = best_cmap[cp]
                    if glyph_name in glyph_order:
                        uppercase.append(glyph_name)
            # Also check for common uppercase glyph name patterns
            if not uppercase:
                for glyph_name in glyph_order:
                    if len(glyph_name) == 1 and glyph_name.isupper():
                        uppercase.append(glyph_name)
                    elif glyph_name.startswith("uni") and len(glyph_name) == 7:
                        # Check if it's a capital letter (uni0041 = A)
                        try:
                            cp = int(glyph_name[3:7], 16)
                            if 0x0041 <= cp <= 0x005A:
                                uppercase.append(glyph_name)
                        except ValueError:
                            pass
        else:
            # Fallback to hardcoded list if no font provided
            uppercase = [chr(ord("A") + i) for i in range(26)]

        if uppercase:
            for base_glyph, variant_glyph in substitutions:
                # Contextual substitution: uppercase letter followed by case-sensitive glyph
                lines.append(
                    f"  sub [{' '.join(uppercase)}] {base_glyph}' by {variant_glyph};"
                )
        else:
            # No uppercase glyphs found, use simple substitution
            for base_glyph, variant_glyph in substitutions:
                lines.append(f"  sub {base_glyph} by {variant_glyph};")

        lines.append("} case;")
        return "\n".join(lines)
