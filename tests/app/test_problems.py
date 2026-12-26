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


def test_a_rejected_field_is_named_in_words():
    detail = "[{'type': 'missing', 'loc': ['body', 'person_role_id'], 'msg': 'Field required'}]"
    assert explain(APIError(422, detail), action="created") == (
        "Nothing was created: a required value is missing — Person role. Check the form and try again."
    )


def test_a_refusal_the_api_words_in_plain_text_is_shown():
    said = explain(APIError(422, "Channel 7 is not connected to this equipment at that time."), action="saved")
    assert said == "Nothing was saved: Channel 7 is not connected to this equipment at that time."


def test_api_error_prints_the_explanation():
    from streamlit.testing.v1 import AppTest

    def body():
        from app.api_client import APIError
        from app.utils.ui_feedback import api_error

        api_error(APIError(503, "ODBC 08001"), action="loaded")

    at = AppTest.from_function(body).run()
    assert [e.value for e in at.error] == [
        "The database is not reachable right now. Nothing was loaded, and no data was lost."
    ]
