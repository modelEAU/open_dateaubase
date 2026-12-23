# /// script
# requires-python = ">=3.13"
# dependencies = ["fonttools", "brotli"]
# ///
"""Rebuild the two web fonts in app/static from their upstream releases.

    uv run scripts/build_fonts.py InterVariable.woff2 JuliaMono-Regular.woff2

Inter:     https://github.com/rsms/inter/releases (v4.1)
JuliaMono: https://github.com/cormullion/juliamono/releases (v0.63.2)

Both are cut down to the characters the app prints. Inter's tabular figures also swap
the hyphen for a digit-wide one, which spreads out dates and names ("NH4 - N"), so
that one substitution is removed. JuliaMono's licence reserves its name, so the cut
version ships as "Deau Mono".
"""

import sys
from pathlib import Path

# Installed by `uv run` from the block above, not in the project's environment.
from fontTools import subset  # pyright: ignore[reportMissingImports]
from fontTools.ttLib import TTFont  # pyright: ignore[reportMissingImports]

OUT = Path(__file__).resolve().parent.parent / "app" / "static"
# Latin, Greek, punctuation, super/subscripts, currency, letterlike, arrows, maths, marks
CHARACTERS = [
    *range(0x20, 0x250), *range(0x2B0, 0x400), *range(0x2010, 0x2070), *range(0x2070, 0x20A0),
    *range(0x20A0, 0x20C0), *range(0x2100, 0x2150), *range(0x2190, 0x2200), *range(0x2200, 0x2270),
    0x25A0, 0x25A1, 0x25CF, 0x25CB, 0x2713, 0x2717,
]


def cut(source: str, target: str, features: list[str], rename: str | None = None) -> None:
    font = TTFont(source)
    options = subset.Options(layout_features=features, name_IDs=["*"], notdef_outline=True)
    cutter = subset.Subsetter(options)
    cutter.populate(unicodes=CHARACTERS)
    cutter.subset(font)
    gsub = font["GSUB"].table if "GSUB" in font else None
    lookups = gsub.LookupList.Lookup if gsub else []
    for record in gsub.FeatureList.FeatureRecord if gsub else []:
        if record.FeatureTag == "tnum":
            for index in record.Feature.LookupListIndex:
                for table in lookups[index].SubTable:
                    table = getattr(table, "ExtSubTable", table)
                    table.mapping = {
                        k: v for k, v in table.mapping.items() if not k.startswith("hyphen")
                    }
    if rename:
        names = {1: rename, 3: rename, 4: rename, 6: rename.replace(" ", ""), 16: rename}
        for record in font["name"].names:
            if record.nameID in names:
                record.string = names[record.nameID]
    font.flavor = "woff2"
    font.save(OUT / target)
    print(f"{target}: {(OUT / target).stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    cut(sys.argv[1], "inter.woff2", ["ccmp", "locl", "kern", "mark", "mkmk", "tnum", "calt"])
    cut(sys.argv[2], "juliamono.woff2", ["ccmp", "locl", "mark", "mkmk", "zero"], "Deau Mono")
