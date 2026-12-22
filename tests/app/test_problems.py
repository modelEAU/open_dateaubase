"""A refused write tells the reader why, in the API's words when they are readable."""

from __future__ import annotations

from app.api_client import APIError
from app.components.problems import explain


def test_a_conflict_the_api_explains_is_shown():
    said = explain(APIError(409, "A sampling point and its process unit must be at the same site."), action="created")
    assert said == "Nothing was created: A sampling point and its process unit must be at the same site."


def test_a_conflict_named_only_by_its_constraint_stays_in_plain_words():
    said = explain(APIError(409, "The database rejected this write: constraint UQ_X was violated."))
    assert "UQ_X" not in said and "conflicts with something already recorded" in said
