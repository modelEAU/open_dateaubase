"""A login is the person its membership names, not a guess from its e-mail."""

from unittest.mock import MagicMock, patch

import pytest
from streamlit.testing.v1 import AppTest

from api.v1.errors import ConflictError
from api.v1.repositories.auth_repository import AuthRepository
from app.auth import current_person_id
from tests.fake_db import recording_cursor

USER = {"user_id": 5, "email": "ada@example.org", "first_name": "Ada", "last_name": "Lovelace"}


def _repo(*, member_of_org: int | None = None, holders: list[tuple] | None = None):
    """A repository whose cursor answers: the login's membership, then the people holding its e-mail."""
    cursor = recording_cursor()
    answers = [
        MagicMock(fetchone=MagicMock(return_value=None if member_of_org is None else (member_of_org,))),
        MagicMock(fetchall=MagicMock(return_value=holders or [])),
        MagicMock(fetchone=MagicMock(return_value=(31,))),
    ]
    cursor.execute.side_effect = answers + [MagicMock()] * 3
    conn = MagicMock()
    conn.cursor.return_value = cursor
    return AuthRepository(conn), cursor


def _statements(cursor) -> list[str]:
    return [call.args[0] for call in cursor.execute.call_args_list]


def test_joining_makes_a_person_from_the_accounts_names():
    repo, cursor = _repo()

    assert repo.join_org(USER, 4, "member") == 31

    insert = next(c for c in cursor.execute.call_args_list if "INSERT INTO [dbo].[Person]" in c.args[0])
    assert insert.args[1:] == ("Ada", "Lovelace", "ada@example.org", True)
    membership = cursor.execute.call_args_list[-1]
    assert "INSERT INTO dbo.[Membership]" in membership.args[0]
    assert membership.args[1:] == (5, 4, 31, "member")


def test_joining_links_the_one_unclaimed_person_carrying_the_e_mail():
    repo, cursor = _repo(holders=[(7, None)])

    assert repo.join_org(USER, 4, "member") == 7

    assert not any("INSERT INTO [dbo].[Person]" in s for s in _statements(cursor))
    assert cursor.execute.call_args_list[-1].args[1:] == (5, 4, 7, "member")


def test_joining_again_writes_nothing_and_returns_the_same_person():
    repo, cursor = _repo(member_of_org=7)

    assert repo.join_org(USER, 4, "member") == 7

    assert not any("INSERT" in s for s in _statements(cursor))


@pytest.mark.parametrize(
    "holders",
    [[(7, 99)], [(7, None), (8, None)]],
    ids=["person_is_another_logins", "two_people_carry_the_address"],
)
def test_joining_refuses_when_the_person_cannot_be_told(holders):
    repo, cursor = _repo(holders=holders)

    with pytest.raises(ConflictError, match="ada@example.org"):
        repo.join_org(USER, 4, "member")

    assert not any("INSERT" in s for s in _statements(cursor))


def test_a_form_defaults_its_author_to_the_signed_in_persons_person():
    persons = [{"person_id": 1, "label": "Someone Else"}, {"person_id": 2, "label": "Ada Lovelace"}]
    with patch("app.auth.get_current_user", return_value={"person_id": 2}):
        assert current_person_id(persons) == 2


def test_no_author_default_when_the_person_is_not_offered():
    persons = [{"person_id": 1, "label": "Someone Else"}]
    with patch("app.auth.get_current_user", return_value={"person_id": 2}):
        assert current_person_id(persons) is None


def test_the_author_is_not_guessed_from_the_e_mail():
    persons = [{"person_id": 1, "label": "Ada", "email": "ada@example.org"}]
    with patch("app.auth.get_current_user", return_value={"email": "ada@example.org", "person_id": None}):
        assert current_person_id(persons) is None


def test_no_author_default_when_signed_out():
    with patch("app.auth.get_current_user", return_value=None):
        assert current_person_id([{"person_id": 1}]) is None


def _created_by_script() -> None:  # pragma: no cover - executed inside AppTest
    from app.components.form_dialog import create_form_dialog

    fields = [
        {
            "name": "created_by_person_id",
            "type": "select",
            "required": False,
            "label": "Created by",
            "options": [
                {"id": 1, "label": "Someone Else"},
                {"id": 2, "label": "Ada Lovelace"},
            ],
            "value": 2,
        },
    ]
    create_form_dialog(fields=fields, on_submit=lambda data: True, title="Create")


def test_a_create_dialog_opens_on_the_default_author_not_none():
    at = AppTest.from_function(_created_by_script, default_timeout=10).run()
    assert not at.exception
    assert at.selectbox[0].value == "Ada Lovelace"
