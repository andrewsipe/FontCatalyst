"""What OpenType tables a font has now, and whether wrap has anything to add."""

from dataclasses import dataclass

from fontTools.ttLib import TTFont


@dataclass
class FontState:
    """Current state of font's OpenType tables."""

    has_cmap: bool = False
    has_unicode_cmap: bool = False
    cmap_entry_count: int = 0

    has_gdef: bool = False
    gdef_has_classes: bool = False
    gdef_has_carets: bool = False

    has_gsub: bool = False
    gsub_lookup_count: int = 0

    has_gpos: bool = False
    gpos_lookup_count: int = 0

    has_kern: bool = False
    kern_pair_count: int = 0

    def is_empty_otl(self) -> bool:
        """Check if OpenType Layout tables are empty."""
        return self.gsub_lookup_count == 0 and self.gpos_lookup_count == 0

    def needs_basic_scaffolding(self) -> bool:
        """Check if basic table scaffolding is needed."""
        return not (self.has_cmap and self.has_gdef and self.has_gsub and self.has_gpos)

    def can_enrich(self) -> bool:
        """Check if font can be enriched (has data to work with)."""
        return self.has_unicode_cmap and self.cmap_entry_count > 0


class FontValidator:
    """Reads a font's OpenType state once, on creation."""

    def __init__(self, font: TTFont):
        self.font = font
        self.state = self._analyze_font_state()

    def _analyze_font_state(self) -> FontState:
        """Analyze current font state."""
        state = FontState()

        # Check cmap
        if "cmap" in self.font:
            state.has_cmap = True
            try:
                best_cmap = self.font.getBestCmap()
                if best_cmap:
                    state.cmap_entry_count = len(best_cmap)
                    # Check for Windows Unicode specifically
                    for table in self.font["cmap"].tables:
                        if table.platformID == 3 and table.platEncID in (1, 10):
                            if getattr(table, "cmap", None):
                                state.has_unicode_cmap = True
                                break
            except Exception:
                pass

        # Check GDEF
        if "GDEF" in self.font:
            state.has_gdef = True
            gdef = self.font["GDEF"].table
            state.gdef_has_classes = gdef.GlyphClassDef is not None
            state.gdef_has_carets = gdef.LigCaretList is not None

        # Check GSUB
        if "GSUB" in self.font:
            state.has_gsub = True
            gsub = self.font["GSUB"].table
            if hasattr(gsub, "LookupList") and gsub.LookupList:
                state.gsub_lookup_count = len(gsub.LookupList.Lookup)

        # Check GPOS
        if "GPOS" in self.font:
            state.has_gpos = True
            gpos = self.font["GPOS"].table
            if hasattr(gpos, "LookupList") and gpos.LookupList:
                state.gpos_lookup_count = len(gpos.LookupList.Lookup)

        # Check kern
        if "kern" in self.font:
            state.has_kern = True
            try:
                kern = self.font["kern"]
                subtables = getattr(kern, "kernTables", None) or getattr(
                    kern, "tables", None
                )
                if subtables:
                    for st in subtables:
                        if getattr(st, "format", 0) == 0:
                            table = getattr(st, "kernTable", None)
                            if table:
                                state.kern_pair_count += len(table)
            except Exception:
                pass

        return state
