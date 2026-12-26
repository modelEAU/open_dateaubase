"""A migration that runs in one transaction stops at its first error.

An error rolls the transaction back, but SSMS and sqlcmd without ``-b`` go on to
the next batch, which would then run on its own.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations"
GUARD = "IF @@TRANCOUNT = 0 SET NOEXEC ON;"


def _batches(script: Path) -> list[str]:
    text = script.read_text(encoding="utf-8-sig")
    return [b.strip() for b in re.split(r"^\s*GO\s*$", text, flags=re.M | re.I) if b.strip()]


TRANSACTIONAL = [
    s for s in sorted(MIGRATIONS.glob("*_mssql*.sql")) if any("BEGIN TRANSACTION;" in b for b in _batches(s))
]


@pytest.mark.parametrize("script", TRANSACTIONAL, ids=lambda s: s.stem)
def test_every_batch_in_the_transaction_is_followed_by_the_guard(script):
    batches = _batches(script)
    begin = next(i for i, b in enumerate(batches) if b.endswith("BEGIN TRANSACTION;"))
    commit = next(i for i, b in enumerate(batches) if b.endswith("COMMIT TRANSACTION;"))
    inside = batches[begin + 1 : commit]
    assert inside
    unguarded = [b[:80] for b, following in zip(inside[::2], inside[1::2] + [""]) if following != GUARD]
    assert not unguarded, f"Follow each of these batches with a batch of `{GUARD}`: {unguarded}"
    assert batches[-1] == "SET NOEXEC OFF;"
