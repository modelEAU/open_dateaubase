"""Database and API names, said in words."""

from __future__ import annotations

import re

import pandas as pd

from app.components.moments import day, moment

_ACRONYMS = {"id": "ID", "das": "DAS", "url": "URL", "utc": "UTC", "qc": "QC"}
_WORD_BREAK = re.compile(r"_|(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_MOMENT = re.compile(r"(_datetime|_at|_time|timestamp|^start|^end|^valid_(from|to))$")
_DAY = re.compile(r"_date$")


def words(name: str) -> str:
    """``PersonRole_ID`` or ``person_role_id`` -> ``Person role ID``."""
    parts = [p for p in _WORD_BREAK.split(name) if p]
    said = [_ACRONYMS.get(p.lower(), p if len(p) > 1 and p.isupper() else p.lower()) for p in parts]
    text = " ".join(said)
    return text[:1].upper() + text[1:]


def in_words(df: pd.DataFrame) -> pd.DataFrame:
    """A copy to show: field names said in words, stored timestamps printed for reading.

    Row order is kept, so a selection index still points into the records behind it.
    """
    out = df.copy()
    for col in out.columns:
        fmt = moment if _MOMENT.search(str(col)) else day if _DAY.search(str(col)) else None
        if fmt is not None:
            out[col] = ["" if v is None or v is pd.NaT or v != v else fmt(v) for v in df[col]]
    taken = {c for c in out.columns if not (isinstance(c, str) and c.islower())}
    names = {c: words(c) for c in out.columns if c not in taken}
    return out.rename(columns={c: n for c, n in names.items() if n not in taken})
