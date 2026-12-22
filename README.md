# FontCatalyst

**Version 2.0.0** · [Docs](https://andrewsipe.github.io/FontCatalyst/)

Fonts downloaded from websites usually come as WOFF or WOFF2 files. Those are web fonts: a normal font packed for faster downloads, which your Mac or PC can't install directly.

`fontcatalyst` unpacks them back into the TTF or OTF that was inside all along, without rebuilding anything, then gives each font a quick health check. It can also pack fonts into WOFF2, and check and repair a font's OpenType features.

## What it does

- **Unpacks web fonts.** WOFF and WOFF2 become installable TTF or OTF files. Nothing inside the font is changed.
- **Checks each font.** Opens every table and reports good, questionable, bad or error, with the reason on the same line.
- **Repairs only what the check found**, and only when you ask with `--repair`.
- **Tidies up afterwards**, if you want: originals into `_archive`, problem fonts into `_quarantine`.
- **Converts** to WOFF2, WOFF, or from TrueType to OTF outlines.

## Install

You need [uv](https://docs.astral.sh/uv/), a small tool that installs Python command-line apps:

```bash
uv tool install "fontcatalyst[otf] @ git+https://github.com/andrewsipe/FontCatalyst.git"
```

To update later, run `uv tool upgrade fontcatalyst`. The `[otf]` part adds two helpers used only when converting to OTF; leave it off if you never do that.

## Try it

Unpacking writes new files next to the web fonts and leaves the originals in place. Put the folder first, because `-ct` can take a folder name of its own:

```bash
fontcatalyst fonts/ -r          # unpack, then print a result for each font
fontcatalyst fonts/ -r -ct      # also sort: new fonts to _converted_top, originals to _archive
```

| Result | What it means |
|---|---|
| **good** | The font is fine and kept as is |
| **questionable** | Kept, with a note (for example, color tables) |
| **bad** | Kept. The line names the repair it needs, the table that can't be read, or the tables it's missing |
| **error** | Couldn't be opened; the line says why |

Run FontCatalyst first, before the other tools, so they work on installable fonts.

## Part of a set of font tools

FontCatalyst is one of a few small tools for collecting and cleaning up fonts. Each does one job, and they're meant to run in this order:

| Tool | What it does |
|---|---|
| **FontCatalyst** | Turns web fonts (WOFF, WOFF2) back into fonts you can install |
| [Filename_Tools](https://github.com/andrewsipe/Filename_Tools) | Tidies filenames into one pattern |
| [FileRenamer](https://github.com/andrewsipe/FileRenamer) | Renames font files from the names inside them, and sets aside duplicates |
| [FontNameID](https://github.com/andrewsipe/FontNameID) | Fixes the names inside the fonts |
| [FontFixer](https://github.com/andrewsipe/FontFixer) | Fixes italic, bold and other technical settings |
| [Ebrium](https://github.com/andrewsipe/Ebrium) | Evens out line spacing across a family |

The [run order](https://andrewsipe.github.io/FontCore/run-order.html) page explains why. For variable fonts, [VarFontStudio](https://github.com/andrewsipe/VarFontStudio) is a Mac app for the step after these: planning instances and their names.

## Reference

### Converting

```bash
fontcatalyst convert -2 woff2 fonts/       # pack for the web (lossless)
fontcatalyst convert -2 otf Family.ttf     # TrueType outlines to CFF
```

`woff` and `woff2` keep the outlines and hints exactly. `otf` refits TrueType outlines as CFF and drops TrueType hinting, with a warning every time. OTF to TTF, and variable TTF to variable OTF, are refused.

### What the check looks at

It opens the file, reads every table, checks that coverage and kerning tables are in order, checks the stored checksums, and makes sure the required tables are there. `--repair` puts coverage and kerning tables in order. A damaged or missing table is reported, never rebuilt or invented.

### TTX

`fontcatalyst ttx -r fonts/` writes a TTX (XML) copy beside each font. Unlike the `ttx` program, it takes whole folders. `-ct` puts the `.ttx` files in `_ttx_top` and the originals in `_archive`.

### OpenType features

`fontcatalyst features` looks at, builds and checks a font's GSUB and GPOS features (it used to be the separate Opentype_Tools package, and `otl` still works).

```bash
fontcatalyst features scan -r fonts/                 # what each font has, and what it could use
fontcatalyst features connect -r fonts/              # preview the features it would build
fontcatalyst features pipeline -r --backup fonts/    # repair and build in one go
```

| Command | What it does |
|---|---|
| `scan` | Lists features, the glyphs no feature uses, and what the other commands could add |
| `wrap` | Adds missing OpenType tables, copies kerning from the old `kern` table, and marks combining accents |
| `connect` | Builds features from glyph names. Fonts change only with `--apply` |
| `aalt` | Builds an `aalt` feature from the others. Fonts change only with `--apply` |
| `verify` | Checks the layout tables without changing anything |
| `sort` | Puts GSUB, GPOS and GDEF coverage tables in order |
| `pipeline` | Runs `wrap`, `connect` and `sort`, checks each font, and saves it once |

**How features are built.** Font editors name alternates by what they're for: `a.sc` is a small capital, `one.tf` a tabular figure, `f_i` a ligature. `connect` reads those names and writes the matching features.

- A font with no features gets every feature its names allow: small capitals, figure styles, superiors, fractions, ordinals, case-sensitive forms, stylistic sets, character variants, swashes and ligatures.
- A font that already has features is somebody's finished work, so it's left alone. To add one yourself, name it: `connect --add smcp,c2sc`. The font's own rules never change.
- An `fi` or `fl` glyph is switched on only when it's about as tall and wide as its letters. Some old fonts keep a star or a blank there. The ones left out are named.
- Glyph names that say nothing are left alone. Language forms (`locl`) and contextual alternates (`calt`) are not built.

The commands that change fonts take `--dry-run`, `-y` and `--backup`, which copies the originals to a `backups` folder first. Later runs leave that folder alone. A font is never saved if it would lose a feature it already has. `fontcatalyst features connect --help` lists every option.

The [docs site](https://andrewsipe.github.io/FontCatalyst/) covers every option. `fontcatalyst --help` lists them too.

## Development

From a clone: `uv tool install --editable '.[otf]'`. Changes are listed in the [changelog](CHANGELOG.md).
