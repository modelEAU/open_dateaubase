"""Wave 4 Track 1D page tests — Datasets, Organization, Audit Log, and thin CRUD pages."""

from __future__ import annotations

import ast
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from streamlit.testing.v1 import AppTest

from app import navigation
from app.api_client import APIError
from app.components.labels import ALL_LABEL
from app.components.schema_registry import describe_table

PAGES = Path(__file__).resolve().parents[2] / "app" / "pages"

ADMIN = {
    "user_id": 1,
    "full_name": "Ada",
    "email": "ada@x",
    "org_id": 1,
    "role": "admin",
    "is_platform_admin": False,
}
MEMBERS = [
    {"user_id": 1, "email": "ada@x", "full_name": "Ada", "role": "admin"},
    {"user_id": 2, "email": "bo@x", "full_name": "Bo", "role": "member"},
]
TOKENS = [
    {
        "service_token_id": 7,
        "label": "plant-importer",
        "created_at": "2026-01-01T00:00:00Z",
        "revoked_at": None,
    },
]
INVITE = {
    "invite_id": 9,
    "org_id": 1,
    "role": "member",
    "token": "tok-persist-123",
    "expires_at": "2026-10-21T00:00:00Z",
}
OWN_DATASET = {
    "dataset_id": 5,
    "name": "Influent Q1",
    "description": None,
    "purpose": None,
    "start_datetime": "2026-01-01T00:00:00Z",
    "end_datetime": "2026-03-31T00:00:00Z",
    "owner_user_id": 1,
    "channel_ids": [3, 4],
    "shared_by": None,
    "shared_with": [2],
}
SHARED_DATASET = {
    **OWN_DATASET,
    "dataset_id": 6,
    "name": "Partner Influent",
    "shared_by": "Partner Lab",
    "shared_with": [],
}


@pytest.fixture(autouse=True)
def _stop_patches():
    yield
    patch.stopall()


def _run_page(name: str, user: dict = ADMIN, **mocks) -> tuple[AppTest, dict[str, MagicMock]]:
    started: dict[str, MagicMock] = {}
    for fn_name, val in mocks.items():
        mock = val if isinstance(val, MagicMock) else MagicMock(return_value=val)
        p = patch(f"app.api_client.{fn_name}", mock)
        started[fn_name] = p.start()
    at = AppTest.from_file(str(PAGES / name), default_timeout=20)
    at.session_state["user"] = user
    return at, started


# ---------------------------------------------------------------------------
# Datasets (F11, F22, F28, F39)
# ---------------------------------------------------------------------------


def test_datasets_shared_row_disables_edit_and_marks_read_only():
    import streamlit as st

    real_df = st.dataframe

    def _select_position(pos: int):
        def _select(frame, **kwargs):
            real_df(frame, **kwargs)
            return {"selection": {"rows": [pos]}}

        return _select

    # Display order sorts by dataset_id: index 0 is OWN_DATASET (5), index 1 is SHARED_DATASET (6)
    at_own, _ = _run_page("datasets.py", list_datasets=[OWN_DATASET, SHARED_DATASET], list_channel_lookup=[])
    with patch("streamlit.dataframe", _select_position(0)):
        at_own.run()
    assert not at_own.exception
    assert not next(b for b in at_own.button if b.label == "Edit").disabled

    at_shared, _ = _run_page("datasets.py", list_datasets=[OWN_DATASET, SHARED_DATASET], list_channel_lookup=[])
    with patch("streamlit.dataframe", _select_position(1)):
        at_shared.run()
    assert not at_shared.exception
    assert next(b for b in at_shared.button if b.label == "Edit").disabled
    assert any("Partner Influent (read-only)" in m.value for m in at_shared.markdown)


def test_datasets_page_has_at_most_one_primary_button_and_table_caption():
    at, _ = _run_page("datasets.py", list_datasets=[OWN_DATASET], list_channel_lookup=[])
    at.run()
    assert not at.exception
    primaries = [b for b in at.button if b.proto.type == "primary"]
    assert len(primaries) <= 1
    assert any(describe_table("Dataset") in c.value for c in at.caption)


def test_datasets_share_dialog_shows_details_and_gates_api_call():
    at, mocks = _run_page(
        "datasets.py",
        list_datasets=[OWN_DATASET],
        list_channel_lookup=[],
        share_dataset=OWN_DATASET,
    )
    at.session_state["_my_orgs"] = [{"org_id": 2, "name": "Partner Lab"}]
    at.run()
    at.selectbox(key="ds_share_pick").select("Influent Q1").run()
    at.number_input(key="ds_share_org").set_value(2).run()
    at.button(key="ds_share").click().run()

    # Share must NOT have executed before confirming the dialog.
    mocks["share_dataset"].assert_not_called()
    dialog_md = " ".join(m.value for m in at.markdown)
    dialog_warn = " ".join(w.value for w in at.warning)
    assert "Influent Q1" in dialog_md
    assert "2 channels" in dialog_md
    assert "2026-01-01 00:00 UTC → 2026-03-31 00:00 UTC" in dialog_md
    assert "Organization 2 (Partner Lab)" in dialog_md
    assert "cannot be recalled" in dialog_warn

    at.button(key="ds_share_confirm").click().run()
    mocks["share_dataset"].assert_called_once_with(5, 2)


def test_datasets_revoke_uses_confirm_dialog_and_surfaces_explain_error():
    at, mocks = _run_page(
        "datasets.py",
        list_datasets=[OWN_DATASET],
        list_channel_lookup=[],
        unshare_dataset=MagicMock(side_effect=APIError(503, "down")),
    )
    at.run()
    at.selectbox(key="ds_share_pick").select("Influent Q1").run()
    at.selectbox(key="ds_revoke_pick").select("Organization 2").run()
    at.button(key="ds_revoke").click().run()

    mocks["unshare_dataset"].assert_not_called()
    next(b for b in at.button if b.label == "Delete").click().run()
    mocks["unshare_dataset"].assert_called_once_with(5, 2)
    assert any("Nothing was revoked" in e.value for e in at.error)


# ---------------------------------------------------------------------------
# Organization (F11, F25)
# ---------------------------------------------------------------------------


def test_org_member_removal_requires_confirmation_and_names_member():
    at, mocks = _run_page(
        "organization.py",
        list_org_members=MEMBERS,
        list_service_tokens=TOKENS,
        remove_member=None,
    )
    at.run()
    at.selectbox(key="org_member_pick").select("Bo <bo@x> (member)").run()
    at.button(key="org_member_remove").click().run()

    mocks["remove_member"].assert_not_called()
    assert any("Bo <bo@x> (member)" in w.value for w in at.warning)
    next(b for b in at.button if b.label == "Delete").click().run()
    mocks["remove_member"].assert_called_once_with(2)


def test_org_token_revocation_requires_confirmation_and_warns_about_importers():
    at, mocks = _run_page(
        "organization.py",
        list_org_members=MEMBERS,
        list_service_tokens=TOKENS,
        revoke_service_token=None,
    )
    at.run()
    at.selectbox(key="org_token_revoke_pick").select("plant-importer").run()
    at.button(key="org_token_revoke").click().run()

    mocks["revoke_service_token"].assert_not_called()
    warnings = " ".join(w.value for w in at.warning)
    assert "plant-importer" in warnings
    assert "importer" in warnings.lower()

    next(b for b in at.button if b.label == "Delete").click().run()
    mocks["revoke_service_token"].assert_called_once_with(7)


def test_org_new_service_token_persists_in_dialog_across_reruns_until_dismissed():
    at, _ = _run_page(
        "organization.py",
        list_org_members=MEMBERS,
        list_service_tokens=[],
        create_service_token={
            "service_token_id": 4,
            "label": "scada-sync",
            "created_at": "2026-01-01T00:00:00Z",
            "token": "tok-once-xyz",
        },
    )
    at.run()
    at.text_input(key="org_token_label").input("scada-sync").run()
    at.button(key="org_token_create").click().run()
    assert any(c.value == "tok-once-xyz" for c in at.code)

    # An incidental rerun must NOT make the one-time token disappear.
    at.run()
    assert any(c.value == "tok-once-xyz" for c in at.code)

    # Clicking Done dismisses the dialog and clears the secret.
    at.button(key="org_secret_dialog_done").click().run()
    assert not any(c.value == "tok-once-xyz" for c in at.code)


def test_org_new_invite_persists_in_dialog_across_reruns_until_dismissed():
    at, _ = _run_page(
        "organization.py",
        list_org_members=MEMBERS,
        list_service_tokens=[],
        create_invite=INVITE,
    )
    at.run()
    at.button(key="org_invite_create").click().run()
    assert any("?invite=tok-persist-123" in c.value for c in at.code)

    at.run()
    assert any("?invite=tok-persist-123" in c.value for c in at.code)

    at.button(key="org_secret_dialog_done").click().run()
    assert not any("?invite=tok-persist-123" in c.value for c in at.code)


# ---------------------------------------------------------------------------
# Audit Log (F38, F46)
# ---------------------------------------------------------------------------


def _audit_entry(**extra) -> dict:
    base = {
        "audit_log_id": 1,
        "user_id": 3,
        "full_name": "Alice Test",
        "email": "alice@example.com",
        "action": "CREATE",
        "resource_type": "SamplingPoint",
        "resource_id": "4",
        "details": {"sampling_point": "Inlet", "site_id": 12, "nested": {"k": 1}},
        "timestamp": "2026-01-01T00:00:00Z",
    }
    base.update(extra)
    return base


def test_audit_log_resource_type_selectbox_and_over_500_caption():
    with patch(
        "app.api_client.get_audit_logs",
        return_value={"total": 750, "items": [_audit_entry()]},
    ) as get_logs:
        at = AppTest.from_file(str(PAGES / "Audit_Log.py"), default_timeout=20).run()
        assert not at.exception
        # Resource type is a selectbox (not a free-text input) with ALL_LABEL + human labels.
        assert len(at.text_input) == 1  # only Author filter
        sb = at.selectbox(key="audit_resource_filter")
        assert ALL_LABEL in sb.options
        assert "Sampling point" in sb.options
        assert any("Showing counts from the last 500 entries" in c.value for c in at.caption)

        sb.select("Sampling point").run()
        assert get_logs.call_args.kwargs["resource_type"] == "SamplingPoint"


def test_audit_log_hides_over_500_caption_when_within_limit_and_renders_deau_table():
    with patch(
        "app.api_client.get_audit_logs",
        return_value={"total": 12, "items": [_audit_entry()]},
    ):
        at = AppTest.from_file(str(PAGES / "Audit_Log.py"), default_timeout=20).run()
        assert not at.exception
        assert not any("Showing counts from the last 500 entries" in c.value for c in at.caption)
        # Scalar details use deau-table; nested dict falls back to st.code; no st.json.
        assert not at.json
        assert any("table class='deau-table'" in m.value and "Inlet" in m.value for m in at.markdown)
        assert any('"k": 1' in c.value for c in at.code)


# ---------------------------------------------------------------------------
# Thin generic_crud pages expose table= matching navigation.py (#81) & F39 dedup
# ---------------------------------------------------------------------------

THIN_CRUD_PAGES: list[str] = [
    "annotation_kinds.py",
    "bin_kinds.py",
    "campaign_kinds.py",
    "data_acquisition_systems.py",
    "equipment_models.py",
    "event_kinds.py",
    "laboratories.py",
    "operation_kinds.py",
    "persons.py",
    "procedures.py",
    "process_unit_kinds.py",
    "quality_codes.py",
    "sample_collection_kinds.py",
    "sample_kinds.py",
    "sample_material_kinds.py",
    "site_kinds.py",
    "units.py",
]


def _render_crud_table_arg(page_file: str) -> str | None:
    tree = ast.parse((PAGES / page_file).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if name == "render_crud_page":
                for kw in node.keywords:
                    if kw.arg == "table" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                        return kw.value.value
    return None


@pytest.mark.parametrize("page_file", THIN_CRUD_PAGES)
def test_thin_crud_page_passes_table_matching_navigation(page_file: str) -> None:
    expected = navigation.page(page_file).table
    assert expected, f"{page_file} has no table in app/navigation.py"
    actual = _render_crud_table_arg(page_file)
    assert actual == expected, f"{page_file} passes table={actual!r}, expected {expected!r}"
    assert describe_table(actual), f"describe_table({actual!r}) is empty"


def test_duplicate_equipment_event_kinds_page_removed() -> None:
    assert not (PAGES / "equipment_event_kinds.py").exists()
    assert "equipment_event_kinds.py" not in {p.file for p in navigation.all_pages()}
