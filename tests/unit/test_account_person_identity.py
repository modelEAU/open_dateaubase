"""An account and the Person it records data as are joined on the e-mail."""

from unittest.mock import MagicMock, patch

from streamlit.testing.v1 import AppTest

from api.v1.repositories.auth_repository import AuthRepository
from app.auth import current_person_id


def _repo(existing_person_id: int | None):
    cursor = MagicMock()
    cursor.fetchone.return_value = (
        None if existing_person_id is None else (existing_person_id,)
    )
    conn = MagicMock()
    conn.cursor.return_value = cursor
    return AuthRepository(conn), cursor


def _statements(cursor) -> list[str]:
    return [call.args[0] for call in cursor.execute.call_args_list]


def test_signup_creates_the_person_the_account_will_record_data_as():
    repo, cursor = _repo(existing_person_id=None)

    repo.ensure_person("ada@example.org", "Ada Lovelace")

    insert = next(s for s in _statements(cursor) if "INSERT" in s)
    assert "[dbo].[Person]" in insert or "dbo.[Person]" in insert
    assert cursor.execute.call_args.args[1:] == ("Ada", "Lovelace", "ada@example.org")


def test_an_account_whose_e_mail_is_already_a_person_gets_no_second_row():
    repo, cursor = _repo(existing_person_id=7)

    repo.ensure_person("ada@example.org", "Ada Lovelace")

    assert not any("INSERT" in s for s in _statements(cursor))


def test_a_one_word_name_leaves_the_last_name_empty():
    repo, cursor = _repo(existing_person_id=None)

    repo.ensure_person("cher@example.org", "Cher")

    assert cursor.execute.call_args.args[1:] == ("Cher", None, "cher@example.org")


def test_a_form_defaults_its_author_to_the_signed_in_account():
    persons = [
        {"person_id": 1, "label": "Someone Else", "email": "other@example.org"},
        {"person_id": 2, "label": "Ada Lovelace", "email": "Ada@Example.org"},
    ]
    with patch("app.auth.get_current_user", return_value={"email": "ada@example.org"}):
        assert current_person_id(persons) == 2


def test_no_author_default_without_a_matching_person():
    persons = [{"person_id": 1, "label": "Someone Else", "email": "other@example.org"}]
    with patch("app.auth.get_current_user", return_value={"email": "ada@example.org"}):
        assert current_person_id(persons) is None


def test_no_author_default_when_signed_out():
    with patch("app.auth.get_current_user", return_value=None):
        assert current_person_id([{"person_id": 1, "email": "a@b.c"}]) is None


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
