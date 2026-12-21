"""Roles inside the active organization: who may read, edit and administer."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from api.database import get_db
from api.main import app
from api.v1.dependencies import owner_or_admin, require_org_admin, require_org_member
from api.v1.endpoints.auth import get_current_user
from api.v1.repositories.audit_repository import AuditRepository
from api.v1.services.auth_service import AuthService, service_principal


def _user(**kwargs) -> dict:
    return {
        "user_id": 1,
        "email": "alice@example.com",
        "first_name": "Alice",
        "last_name": "Liddell",
        "full_name": "Alice Liddell",
        "password_hash": "",
        "is_active": True,
        "is_verified": True,
        "token_version": 0,
        "is_platform_admin": False,
        "created_at": "2024-01-01T00:00:00",
        "updated_at": "2024-01-01T00:00:00",
        **kwargs,
    }


def _principal(role: str | None, user_id: int = 1) -> dict:
    return {**_user(user_id=user_id), "org_id": 4, "role": role}


# --- role resolution ---------------------------------------------------------


def test_token_user_carries_role_in_active_org():
    repo = MagicMock()
    svc = AuthService(repo)
    repo.get_user_by_id.return_value = _user()
    repo.org_membership.return_value = {"role": "member", "person_id": 12}

    user = svc.get_current_user_from_token(svc._generate_token({"user_id": 1, "email": "alice@example.com", "token_version": 0}, 4))

    assert (user["org_id"], user["role"]) == (4, "member")
    repo.org_membership.assert_called_once_with(1, 4)
    assert user["person_id"] == 12


def test_removed_member_keeps_token_but_loses_role():
    repo = MagicMock()
    svc = AuthService(repo)
    repo.get_user_by_id.return_value = _user()
    repo.org_membership.return_value = None

    user = svc.get_current_user_from_token(svc._generate_token({"user_id": 1, "email": "alice@example.com", "token_version": 0}, 4))

    assert user["role"] is None


def test_platform_admin_is_admin_of_any_org():
    repo = MagicMock()
    svc = AuthService(repo)
    repo.get_user_by_id.return_value = _user(is_platform_admin=True)
    repo.org_membership.return_value = None

    user = svc.get_current_user_from_token(svc._generate_token({"user_id": 1, "email": "alice@example.com", "token_version": 0}, 4))

    assert user["role"] == "admin"


def test_service_token_is_a_member_of_its_org_only():
    principal = service_principal({"service_token_id": 3, "org_id": 5, "label": "importer", "created_at": None})
    assert principal["role"] == "member"
    assert principal["org_id"] == 5
    assert principal["is_platform_admin"] is False


# --- route guards ------------------------------------------------------------


@pytest.mark.parametrize("role", ["guest", None])
def test_only_admins_and_members_pass_the_data_guard(role):
    with pytest.raises(HTTPException) as exc:
        require_org_member(_principal(role))
    assert exc.value.status_code == 403


@pytest.mark.parametrize("role", ["admin", "member"])
def test_admins_and_members_pass_the_data_guard(role):
    assert require_org_member(_principal(role))["role"] == role


def test_member_fails_the_admin_guard():
    with pytest.raises(HTTPException) as exc:
        require_org_admin(_principal("member"))
    assert exc.value.status_code == 403


@pytest.fixture
def as_user():
    def _as(principal: dict):
        app.dependency_overrides[get_current_user] = lambda: principal
        app.dependency_overrides[get_db] = lambda: MagicMock()
        return TestClient(app)

    yield _as
    app.dependency_overrides.pop(get_db, None)


@pytest.mark.parametrize("path", ["/api/v1/sites", "/api/v1/campaigns/lookup", "/api/v1/equipment", "/api/v1/channels"])
def test_guest_gets_403_on_data_routes(as_user, path):
    assert as_user(_principal("guest")).get(path).status_code == 403


def test_member_cannot_read_audit_log(as_user):
    assert as_user(_principal("member")).get("/api/v1/audit/logs").status_code == 403


# --- owner-or-admin ----------------------------------------------------------


def _conn_owning(owner_id):
    conn = MagicMock()
    conn.cursor.return_value.execute.return_value.fetchone.return_value = (
        None if owner_id is ... else (owner_id,)
    )
    return conn


def _request(site_id: int = 10):
    return SimpleNamespace(path_params={"site_id": site_id})


check_site = owner_or_admin("Site", "Site_ID", "site_id")


def test_member_cannot_edit_another_members_row():
    with pytest.raises(HTTPException) as exc:
        check_site(_request(), _principal("member", user_id=1), _conn_owning(2))
    assert exc.value.status_code == 403


def test_member_cannot_edit_an_unowned_row():
    with pytest.raises(HTTPException):
        check_site(_request(), _principal("member", user_id=1), _conn_owning(None))


def test_member_edits_own_row():
    check_site(_request(), _principal("member", user_id=1), _conn_owning(1))


def test_admin_edits_any_row_without_lookup():
    conn = _conn_owning(2)
    check_site(_request(), _principal("admin"), conn)
    conn.cursor.assert_not_called()


def test_missing_row_is_left_to_the_endpoint():
    check_site(_request(), _principal("member"), _conn_owning(...))


@pytest.mark.parametrize(
    "method, path",
    [
        ("put", "/api/v1/sites/10"),
        ("patch", "/api/v1/sites/10"),
        ("delete", "/api/v1/sites/10"),
        ("put", "/api/v1/equipment/10"),
        ("patch", "/api/v1/equipment/10"),
        ("delete", "/api/v1/equipment/10"),
        ("post", "/api/v1/equipment/10/commission"),
        ("post", "/api/v1/equipment/10/decommission"),
        ("post", "/api/v1/equipment/10/relocate"),
        ("post", "/api/v1/equipment/10/rewire"),
        ("post", "/api/v1/equipment/10/register-interface"),
        ("put", "/api/v1/channels/10"),
        ("delete", "/api/v1/channels/10"),
        ("put", "/api/v1/campaigns/10"),
        ("patch", "/api/v1/campaigns/10"),
        ("delete", "/api/v1/campaigns/10"),
        ("post", "/api/v1/campaigns/10/deployments"),
        ("delete", "/api/v1/campaigns/10/deployments/5"),
        ("put", "/api/v1/ingest/lookup/laboratories/10"),
        ("delete", "/api/v1/ingest/lookup/laboratories/10"),
        ("put", "/api/v1/vocab/watersheds/10"),
        ("delete", "/api/v1/vocab/watersheds/10"),
        ("put", "/api/v1/vocab/watersheds/10/land-use"),
        ("put", "/api/v1/vocab/procedures/10"),
        ("delete", "/api/v1/vocab/procedures/10"),
        ("patch", "/api/v1/value-binning-axes/10"),
        ("delete", "/api/v1/value-binning-axes/10"),
    ],
)
def test_edit_routes_refuse_a_non_owner(method, path):
    principal = _principal("member", user_id=1)
    app.dependency_overrides[get_current_user] = lambda: principal
    app.dependency_overrides[get_db] = lambda: _conn_owning(2)
    try:
        resp = getattr(TestClient(app), method)(path, **({} if method == "delete" else {"json": {}}))
    finally:
        app.dependency_overrides.pop(get_db, None)
    assert resp.status_code == 403


@pytest.mark.parametrize(
    "path, body",
    [
        ("/api/v1/ingest/lookup/laboratories", {"name": "Lab"}),
        ("/api/v1/vocab/watersheds", {"name": "Basin"}),
        ("/api/v1/vocab/procedures", {"procedure_name": "SOP"}),
        ("/api/v1/value-binning-axes", {}),
    ],
)
def test_members_create_their_organizations_records(as_user, path, body):
    as_user(_principal("member"))
    assert TestClient(app, raise_server_exceptions=False).post(path, json=body).status_code != 403


check_procedure = owner_or_admin("Procedures", "Procedure_ID", "procedure_id", curated=True)


def test_no_one_edits_a_procedure_every_organization_shares():
    shared = SimpleNamespace(path_params={"procedure_id": 4})
    with pytest.raises(HTTPException) as exc:
        check_procedure(shared, _principal("admin"), _conn_owning(None))
    assert exc.value.status_code == 403


def test_admin_edits_the_organizations_own_procedure():
    check_procedure(SimpleNamespace(path_params={"procedure_id": 4}), _principal("admin"), _conn_owning(7))


@pytest.fixture
def links(monkeypatch):
    """Stub the model-procedure link lookups: ``links(procedure_org, link_orgs)``."""
    from api.v1.repositories import equipment_repository, ownership_repository

    def _set(procedure_org, link_orgs: list):
        monkeypatch.setattr(ownership_repository, "get_row_org", lambda *a: procedure_org)
        monkeypatch.setattr(equipment_repository, "model_procedure_link_orgs", lambda *a: link_orgs)
        removed = MagicMock(return_value=True)
        monkeypatch.setattr(equipment_repository, "remove_model_procedure", removed)
        return removed

    return _set


@pytest.mark.parametrize("procedure_org", [(None,), (4,)])
def test_member_links_a_curated_or_own_procedure_for_the_organization(as_user, links, procedure_org):
    links(procedure_org, [])
    resp = as_user(_principal("member")).post("/api/v1/equipment/models/1/procedures", json={"procedure_id": 4})
    assert resp.status_code == 201
    assert resp.json()["curated"] is False


def test_model_link_needs_a_visible_procedure(as_user, links):
    links(None, [])
    resp = as_user(_principal("member")).post("/api/v1/equipment/models/1/procedures", json={"procedure_id": 4})
    assert resp.status_code == 404


@pytest.mark.parametrize("rule", ["UQ_EquipmentModelHasProcedures_Link", "vw_RedundantProcedureLinks"])
def test_a_link_the_database_already_holds_conflicts(as_user, links, rule):
    from api.dialect import IntegrityViolation

    links((None,), [])
    conn = MagicMock()
    conn.cursor.return_value.execute.side_effect = IntegrityViolation("duplicate", "unique", rule)
    client = as_user(_principal("member"))
    app.dependency_overrides[get_db] = lambda: conn
    resp = client.post("/api/v1/equipment/models/1/procedures", json={"procedure_id": 4})
    assert resp.status_code == 409


@pytest.mark.parametrize("link_orgs, status, removed", [([4], 204, True), ([None], 403, False), ([], 404, False)])
def test_only_the_organizations_own_model_link_is_removed(as_user, links, link_orgs, status, removed):
    remove = links((None,), link_orgs)
    resp = as_user(_principal("member")).delete("/api/v1/equipment/models/1/procedures/4")
    assert resp.status_code == status
    assert remove.called is removed


def test_guest_cannot_link_procedures(as_user, links):
    links((None,), [])
    resp = as_user(_principal("guest")).post("/api/v1/equipment/models/1/procedures", json={"procedure_id": 4})
    assert resp.status_code == 403


def test_equipment_owner_change_is_admin_only(as_user):
    resp = as_user(_principal("member")).put("/api/v1/equipment/10/owner", json={"user_id": 2})
    assert resp.status_code == 403


# --- platform admin entry ----------------------------------------------------


def test_platform_admin_may_enter_a_non_member_org():
    repo = MagicMock()
    repo.is_member.return_value = False
    repo.get_user_by_id.return_value = _user(is_platform_admin=True)

    result = AuthService(repo).switch_org(_user(is_platform_admin=True), 9)

    assert result["org_id"] == 9 and result["platform_admin_entry"] is True


def test_member_switch_is_not_a_platform_admin_entry():
    repo = MagicMock()
    repo.is_member.return_value = True
    repo.get_user_by_id.return_value = _user(is_platform_admin=True)

    result = AuthService(repo).switch_org(_user(is_platform_admin=True), 9)

    assert result["platform_admin_entry"] is False


# --- audit -------------------------------------------------------------------


def test_audit_write_failure_propagates():
    conn = MagicMock()
    conn.cursor.return_value.execute.side_effect = RuntimeError("db down")

    with pytest.raises(RuntimeError):
        AuditRepository(conn).log(action="LOGIN", resource_type="UserAccount")


# --- membership administration ----------------------------------------------


def test_member_cannot_change_roles(as_user):
    resp = as_user(_principal("member")).patch("/api/v1/org/members/2", json={"role": "admin"})
    assert resp.status_code == 403


def test_role_must_be_known(as_user):
    resp = as_user(_principal("admin")).patch("/api/v1/org/members/2", json={"role": "owner"})
    assert resp.status_code == 422


# --- last admin --------------------------------------------------------------


@pytest.mark.parametrize("method, kwargs", [("patch", {"json": {"role": "member"}}), ("delete", {})])
def test_last_admin_cannot_be_demoted_or_removed(method, kwargs):
    from unittest.mock import patch

    from api.v1.repositories import org_repository

    app.dependency_overrides[get_current_user] = lambda: _principal("admin")
    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        with (
            patch.object(org_repository, "member_role", return_value="admin"),
            patch.object(org_repository, "admin_count", return_value=1),
        ):
            resp = getattr(TestClient(app), method)("/api/v1/org/members/2", **kwargs)
    finally:
        app.dependency_overrides.pop(get_db, None)
    assert resp.status_code == 409
