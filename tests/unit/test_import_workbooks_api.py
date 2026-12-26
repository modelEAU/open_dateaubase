"""FastAPI TestClient tests for ImportRecipes and CampaignWorkbooks endpoints."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

import api.database as database
from api.main import app
from api.v1.dependencies import get_current_user
from api.v1.repositories import campaign_repository, import_workbook_repository
from api.v1.repositories.audit_repository import AuditRepository

NOW = datetime(2026, 12, 23, 15, 0, tzinfo=timezone.utc)


def _user(
    *,
    user_id: int = 10,
    org_id: int = 1,
    role: str = "member",
) -> dict[str, Any]:
    return {
        "user_id": user_id,
        "email": f"u{user_id}@org{org_id}.example",
        "first_name": "Test",
        "last_name": f"User{user_id}",
        "full_name": f"Test User{user_id}",
        "person_id": user_id,
        "is_active": True,
        "is_verified": True,
        "is_platform_admin": False,
        "created_at": NOW,
        "updated_at": NOW,
        "org_id": org_id,
        "role": role,
    }


def _sample_recipe_payload(target_kind: str = "lab") -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "target_kind": target_kind,
        "header_row": 0,
        "data_start_row": 1,
        "sheet_pattern": "Sheet1",
        "virtual_columns": [],
        "steps": [{"op": "strip", "columns": ["Station"]}],
        "target_mappings": {"Station": "sampling_point_label", "Val": "value"},
        "default_values_by_name": {"parameter": "COD", "unit": "mg/L"},
        "column_signatures": ["Timestamp", "Station", "Val"],
        "validation_rules": [],
    }


class _FakeStore:
    """In-memory fake simulating RLS visibility, shares, campaign roles, and audits."""

    def __init__(self) -> None:
        self.orgs: dict[int, str] = {1: "Alpha Lab", 2: "Beta Utility", 3: "Gamma Bystander"}
        self.recipes: dict[int, dict[str, Any]] = {}
        self.recipe_shares: set[tuple[int, int]] = set()
        self.next_recipe_id = 1

        self.campaigns: dict[int, int] = {100: 1, 200: 2}  # campaign_id -> org_id
        self.campaign_roles: dict[tuple[int, int], str] = {}  # (campaign_id, user_id) -> role
        self.workbooks: dict[int, dict[str, Any]] = {}
        self.next_workbook_id = 1

        self.audits: list[dict[str, Any]] = []
        self.active_user: dict[str, Any] = _user(user_id=10, org_id=1, role="member")

    # -- Recipe repo methods (simulate RLS + app private filter) --

    def _recipe_visible(
        self,
        rec: dict[str, Any],
        org_id: int,
        user_id: int | None,
        is_org_admin: bool,
    ) -> bool:
        if rec["org_id"] == org_id:
            if rec["visibility"] == "private" and not is_org_admin and rec["owner_user_id"] != user_id:
                return False
            return True
        if rec["visibility"] == "public_template":
            return True
        if rec["visibility"] == "shared_orgs" and (rec["import_recipe_id"], org_id) in self.recipe_shares:
            return True
        return False

    def _serialize_recipe(self, rec: dict[str, Any], viewer_org_id: int) -> dict[str, Any]:
        is_own = rec["org_id"] == viewer_org_id
        return {
            "import_recipe_id": rec["import_recipe_id"],
            "name": rec["name"],
            "description": rec["description"],
            "target_kind": rec["target_kind"],
            "visibility": rec["visibility"],
            "schema_version": rec["schema_version"],
            "recipe_json": dict(rec["recipe_json"]),
            "created_at": rec["created_at"],
            "updated_at": rec["updated_at"],
            "owner_user_id": rec["owner_user_id"],
            "shared_by": None if is_own else self.orgs[rec["org_id"]],
            "shared_with": sorted(o for r, o in self.recipe_shares if r == rec["import_recipe_id"])
            if is_own
            else [],
        }

    def list_recipes(
        self,
        _conn,
        org_id: int,
        *,
        user_id: int | None = None,
        is_org_admin: bool = False,
        recipe_id: int | None = None,
        target_kind: str | None = None,
        visibility: str | None = None,
    ) -> list[dict[str, Any]]:
        out = []
        for rec in sorted(self.recipes.values(), key=lambda x: x["import_recipe_id"]):
            if not self._recipe_visible(rec, org_id, user_id, is_org_admin):
                continue
            if recipe_id is not None and rec["import_recipe_id"] != recipe_id:
                continue
            if target_kind is not None and rec["target_kind"] != target_kind:
                continue
            if visibility is not None and rec["visibility"] != visibility:
                continue
            out.append(self._serialize_recipe(rec, org_id))
        return out

    def get_recipe(
        self,
        conn,
        org_id: int,
        recipe_id: int,
        *,
        user_id: int | None = None,
        is_org_admin: bool = False,
    ) -> dict[str, Any] | None:
        found = self.list_recipes(
            conn,
            org_id,
            user_id=user_id,
            is_org_admin=is_org_admin,
            recipe_id=recipe_id,
        )
        return found[0] if found else None

    def create_recipe(self, _conn, data: dict[str, Any]) -> int:
        rid = self.next_recipe_id
        self.next_recipe_id += 1
        self.recipes[rid] = {
            "import_recipe_id": rid,
            "org_id": self.active_user["org_id"],
            "owner_user_id": self.active_user["user_id"],
            "name": data["name"],
            "description": data.get("description"),
            "target_kind": data["target_kind"],
            "visibility": data.get("visibility", "org"),
            "schema_version": data.get("schema_version") or "1.0",
            "recipe_json": dict(data["recipe_json"]),
            "created_at": NOW,
            "updated_at": NOW,
        }
        return rid

    def patch_recipe(self, _conn, recipe_id: int, data: dict[str, Any]) -> bool:
        rec = self.recipes.get(recipe_id)
        if rec is None:
            return False
        for key in ("name", "description", "target_kind", "visibility", "schema_version", "recipe_json"):
            if key in data:
                rec[key] = dict(data[key]) if key == "recipe_json" else data[key]
        rec["updated_at"] = NOW
        return True

    def delete_recipe(self, _conn, recipe_id: int) -> bool:
        self.recipe_shares = {(r, o) for r, o in self.recipe_shares if r != recipe_id}
        return self.recipes.pop(recipe_id, None) is not None

    def org_exists(self, _conn, org_id: int) -> bool:
        return org_id in self.orgs

    def share_recipe(self, _conn, recipe_id: int, target_org_id: int) -> None:
        self.recipe_shares.add((recipe_id, target_org_id))

    def unshare_recipe(self, _conn, recipe_id: int, target_org_id: int) -> bool:
        pair = (recipe_id, target_org_id)
        if pair not in self.recipe_shares:
            return False
        self.recipe_shares.remove(pair)
        return True

    # -- Campaign role + workbook repo methods --

    def collaborator_role(self, _conn, campaign_id: int, user_id: int):
        if self.campaigns.get(campaign_id) != self.active_user["org_id"]:
            return None
        return (self.campaign_roles.get((campaign_id, user_id)),)

    def list_campaign_workbooks(self, _conn, campaign_id: int, *, workbook_id: int | None = None):
        out = []
        for wb in sorted(self.workbooks.values(), key=lambda x: x["campaign_workbook_id"]):
            if wb["org_id"] != self.active_user["org_id"] or wb["campaign_id"] != campaign_id:
                continue
            if workbook_id is not None and wb["campaign_workbook_id"] != workbook_id:
                continue
            out.append({k: v for k, v in wb.items() if k != "org_id"})
        return out

    def get_campaign_workbook(self, conn, campaign_id: int, workbook_id: int):
        found = self.list_campaign_workbooks(conn, campaign_id, workbook_id=workbook_id)
        return found[0] if found else None

    def create_campaign_workbook(self, _conn, campaign_id: int, data: dict[str, Any]) -> int:
        wid = self.next_workbook_id
        self.next_workbook_id += 1
        self.workbooks[wid] = {
            "campaign_workbook_id": wid,
            "campaign_id": campaign_id,
            "org_id": self.active_user["org_id"],
            "import_recipe_id": data.get("import_recipe_id"),
            "name": data["name"],
            "description": data.get("description"),
            "target_kind": data["target_kind"],
            "recipe_json": dict(data["recipe_json"]),
            "config_json": dict(data["config_json"]),
            "committed_hashes": [],
            "created_at": NOW,
            "updated_at": NOW,
            "owner_user_id": self.active_user["user_id"],
        }
        return wid

    def patch_campaign_workbook(self, _conn, campaign_id: int, workbook_id: int, data: dict[str, Any]) -> bool:
        wb = self.workbooks.get(workbook_id)
        if wb is None or wb["campaign_id"] != campaign_id or wb["org_id"] != self.active_user["org_id"]:
            return False
        for key in ("name", "description", "recipe_json", "config_json"):
            if key in data:
                wb[key] = dict(data[key]) if key in ("recipe_json", "config_json") else data[key]
        wb["updated_at"] = NOW
        return True

    def merge_committed_hashes(
        self,
        _conn,
        campaign_id: int,
        workbook_id: int,
        row_hashes: list[str],
        *,
        last_synced_at_iso: str,
    ):
        wb = self.workbooks.get(workbook_id)
        if wb is None or wb["campaign_id"] != campaign_id or wb["org_id"] != self.active_user["org_id"]:
            return None
        seen = set(wb["committed_hashes"])
        added = 0
        skipped = 0
        for h in row_hashes:
            if h in seen:
                skipped += 1
            else:
                seen.add(h)
                wb["committed_hashes"].append(h)
                added += 1
        wb["config_json"]["last_synced_at"] = last_synced_at_iso
        wb["updated_at"] = NOW
        return {
            "campaign_workbook_id": workbook_id,
            "campaign_id": campaign_id,
            "added_count": added,
            "skipped_count": skipped,
            "total_committed": len(wb["committed_hashes"]),
            "committed_hashes": list(wb["committed_hashes"]),
            "last_synced_at": last_synced_at_iso,
            "updated_at": NOW,
        }

    def delete_campaign_workbook(self, _conn, campaign_id: int, workbook_id: int) -> bool:
        wb = self.workbooks.get(workbook_id)
        if wb is None or wb["campaign_id"] != campaign_id or wb["org_id"] != self.active_user["org_id"]:
            return False
        del self.workbooks[workbook_id]
        return True


@pytest.fixture
def env(monkeypatch):
    store = _FakeStore()
    conn = MagicMock()
    monkeypatch.setattr(database, "get_connection", lambda *_a, **_kw: conn)
    monkeypatch.setattr(import_workbook_repository, "list_recipes", store.list_recipes)
    monkeypatch.setattr(import_workbook_repository, "get_recipe", store.get_recipe)
    monkeypatch.setattr(import_workbook_repository, "create_recipe", store.create_recipe)
    monkeypatch.setattr(import_workbook_repository, "patch_recipe", store.patch_recipe)
    monkeypatch.setattr(import_workbook_repository, "delete_recipe", store.delete_recipe)
    monkeypatch.setattr(import_workbook_repository, "org_exists", store.org_exists)
    monkeypatch.setattr(import_workbook_repository, "share_recipe", store.share_recipe)
    monkeypatch.setattr(import_workbook_repository, "unshare_recipe", store.unshare_recipe)
    monkeypatch.setattr(import_workbook_repository, "list_campaign_workbooks", store.list_campaign_workbooks)
    monkeypatch.setattr(import_workbook_repository, "get_campaign_workbook", store.get_campaign_workbook)
    monkeypatch.setattr(import_workbook_repository, "create_campaign_workbook", store.create_campaign_workbook)
    monkeypatch.setattr(import_workbook_repository, "patch_campaign_workbook", store.patch_campaign_workbook)
    monkeypatch.setattr(import_workbook_repository, "merge_committed_hashes", store.merge_committed_hashes)
    monkeypatch.setattr(import_workbook_repository, "delete_campaign_workbook", store.delete_campaign_workbook)
    monkeypatch.setattr(campaign_repository, "collaborator_role", store.collaborator_role)
    monkeypatch.setattr(
        AuditRepository,
        "log",
        lambda self, action, resource_type, **kw: store.audits.append(
            {"action": action, "resource_type": resource_type, **kw}
        ),
    )
    app.dependency_overrides[get_current_user] = lambda: store.active_user
    yield TestClient(app), store
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# ImportRecipe CRUD, visibility, sharing, export/import
# ---------------------------------------------------------------------------


def test_recipe_create_rejects_org_local_ids_and_data_rows(env):
    client, store = env
    store.active_user = _user(user_id=10, org_id=1, role="member")

    bad_rows = {
        "name": "Leaky",
        "target_kind": "lab",
        "recipe_json": {**_sample_recipe_payload("lab"), "rows": [{"a": 1}]},
    }
    assert client.post("/api/v1/import-recipes", json=bad_rows).status_code == 422

    bad_id = {
        "name": "Leaky ID",
        "target_kind": "sensor",
        "recipe_json": {
            **_sample_recipe_payload("sensor"),
            "steps": [{"op": "bind", "channel_id": 99}],
        },
    }
    assert client.post("/api/v1/import-recipes", json=bad_id).status_code == 422


def test_recipe_visibility_private_org_shared_and_public(env):
    client, store = env
    # User 10 (Org 1 member) creates one of each visibility
    store.active_user = _user(user_id=10, org_id=1, role="member")
    r_priv = client.post(
        "/api/v1/import-recipes",
        json={"name": "My Private", "target_kind": "lab", "visibility": "private", "recipe_json": _sample_recipe_payload("lab")},
    ).json()["import_recipe_id"]
    r_org = client.post(
        "/api/v1/import-recipes",
        json={"name": "Org Recipe", "target_kind": "sensor", "visibility": "org", "recipe_json": _sample_recipe_payload("sensor")},
    ).json()["import_recipe_id"]
    r_shared = client.post(
        "/api/v1/import-recipes",
        json={"name": "Shared Recipe", "target_kind": "event", "visibility": "shared_orgs", "recipe_json": _sample_recipe_payload("event")},
    ).json()["import_recipe_id"]
    r_pub = client.post(
        "/api/v1/import-recipes",
        json={"name": "Public Template", "target_kind": "calibration", "visibility": "public_template", "recipe_json": _sample_recipe_payload("calibration")},
    ).json()["import_recipe_id"]

    # Share r_shared with Org 2
    res_share = client.put(f"/api/v1/import-recipes/{r_shared}/shares/2")
    assert res_share.status_code == 200
    assert res_share.json()["shared_with"] == [2]
    assert store.audits[-1]["action"] == "IMPORT_RECIPE_SHARE"

    # Cannot share an 'org' recipe without setting visibility='shared_orgs' first
    assert client.put(f"/api/v1/import-recipes/{r_org}/shares/2").status_code == 409
    # Cannot share with own org or unknown org
    assert client.put(f"/api/v1/import-recipes/{r_shared}/shares/1").status_code == 400
    assert client.put(f"/api/v1/import-recipes/{r_shared}/shares/999").status_code == 404

    # Another member in Org 1 (user 11) sees org/shared/public, NOT user 10's private recipe
    store.active_user = _user(user_id=11, org_id=1, role="member")
    ids_u11 = {r["import_recipe_id"] for r in client.get("/api/v1/import-recipes").json()}
    assert ids_u11 == {r_org, r_shared, r_pub}
    assert client.get(f"/api/v1/import-recipes/{r_priv}").status_code == 404
    # Non-owner member cannot edit or delete user 10's org recipe
    assert client.patch(f"/api/v1/import-recipes/{r_org}", json={"name": "Hijack"}).status_code == 403
    assert client.delete(f"/api/v1/import-recipes/{r_org}").status_code == 403

    # Org 1 admin sees ALL own-org recipes including private, and can patch them
    store.active_user = _user(user_id=1, org_id=1, role="admin")
    ids_admin = {r["import_recipe_id"] for r in client.get("/api/v1/import-recipes").json()}
    assert ids_admin == {r_priv, r_org, r_shared, r_pub}
    assert client.patch(f"/api/v1/import-recipes/{r_priv}", json={"description": "Admin reviewed"}).status_code == 200

    # Org 2 sees r_shared and r_pub with shared_by='Alpha Lab' and shared_with=[]
    store.active_user = _user(user_id=20, org_id=2, role="admin")
    org2_list = client.get("/api/v1/import-recipes").json()
    assert {r["import_recipe_id"] for r in org2_list} == {r_shared, r_pub}
    for r in org2_list:
        assert r["shared_by"] == "Alpha Lab"
        assert r["shared_with"] == []

    # Org 2 (even admin) CANNOT edit, delete, or re-share Org 1's recipes
    assert client.patch(f"/api/v1/import-recipes/{r_shared}", json={"name": "Nope"}).status_code == 403
    assert client.delete(f"/api/v1/import-recipes/{r_pub}").status_code == 403
    assert client.put(f"/api/v1/import-recipes/{r_shared}/shares/3").status_code == 403

    # Org 3 (bystander) sees ONLY public_template
    store.active_user = _user(user_id=30, org_id=3, role="member")
    ids_org3 = {r["import_recipe_id"] for r in client.get("/api/v1/import-recipes").json()}
    assert ids_org3 == {r_pub}

    # Owner revokes Org 2's share -> Org 2 immediately loses r_shared
    store.active_user = _user(user_id=10, org_id=1, role="member")
    assert client.delete(f"/api/v1/import-recipes/{r_shared}/shares/2").status_code == 204
    assert store.audits[-1]["action"] == "IMPORT_RECIPE_UNSHARE"

    store.active_user = _user(user_id=20, org_id=2, role="member")
    ids_org2_after = {r["import_recipe_id"] for r in client.get("/api/v1/import-recipes").json()}
    assert ids_org2_after == {r_pub}


def test_recipe_export_and_import_isolation(env):
    client, store = env
    store.active_user = _user(user_id=10, org_id=1, role="member")
    rid = client.post(
        "/api/v1/import-recipes",
        json={
            "name": "Portable Lab Sheet",
            "description": "Weekly grab samples",
            "target_kind": "lab",
            "visibility": "public_template",
            "recipe_json": _sample_recipe_payload("lab"),
        },
    ).json()["import_recipe_id"]

    # Even if corrupted legacy keys somehow existed in DB, export strips them strictly
    store.recipes[rid]["recipe_json"]["org_id"] = 1
    store.recipes[rid]["recipe_json"]["rows"] = [{"secret": "data"}]
    store.recipes[rid]["recipe_json"]["sampling_point_id"] = 42

    exported = client.get(f"/api/v1/import-recipes/{rid}/export")
    assert exported.status_code == 200
    body = exported.json()
    assert set(body.keys()) == {"format", "schema_version", "name", "description", "target_kind", "recipe"}
    assert "org_id" not in body and "owner_user_id" not in body and "import_recipe_id" not in body
    assert "rows" not in body["recipe"] and "sampling_point_id" not in body["recipe"]

    # Org 2 imports the exported JSON cleanly
    store.active_user = _user(user_id=20, org_id=2, role="member")
    imported = client.post("/api/v1/import-recipes/import", json=body)
    assert imported.status_code == 201
    imp = imported.json()
    assert imp["import_recipe_id"] != rid
    assert imp["name"] == "Portable Lab Sheet"
    assert imp["shared_by"] is None
    assert imp["owner_user_id"] == 20

    # Importing a tampered JSON containing org_id or entity_bindings is refused with 422
    tampered_top = {**body, "org_id": 1}
    assert client.post("/api/v1/import-recipes/import", json=tampered_top).status_code == 422
    tampered_nested = {**body, "recipe": {**body["recipe"], "entity_bindings": {"A": 1}}}
    assert client.post("/api/v1/import-recipes/import", json=tampered_nested).status_code == 422


# ---------------------------------------------------------------------------
# CampaignWorkbook multi-workbook CRUD, cross-org instantiation, campaign roles
# ---------------------------------------------------------------------------


def test_campaign_workbook_multi_crud_cross_org_instantiation_and_commits(env):
    client, store = env
    # Org 1 publishes a public template recipe
    store.active_user = _user(user_id=10, org_id=1, role="member")
    pub_id = client.post(
        "/api/v1/import-recipes",
        json={
            "name": "Standard Sensor CSV",
            "target_kind": "sensor",
            "visibility": "public_template",
            "recipe_json": _sample_recipe_payload("sensor"),
        },
    ).json()["import_recipe_id"]

    # Org 2 member creates TWO workbooks on Campaign 200:
    # 1) instantiated from Org 1's public template -> blank local bindings
    # 2) created directly for lab data
    store.active_user = _user(user_id=20, org_id=2, role="member")
    wb1_res = client.post(
        "/api/v1/campaigns/200/workbooks",
        json={"name": "Influent Probes", "import_recipe_id": pub_id},
    )
    assert wb1_res.status_code == 201
    wb1 = wb1_res.json()
    assert wb1["campaign_id"] == 200
    assert wb1["import_recipe_id"] == pub_id
    assert wb1["target_kind"] == "sensor"
    assert wb1["config_json"]["entity_bindings"] == {}
    assert wb1["config_json"]["default_campaign_id"] == 200
    assert wb1["committed_hashes"] == []

    wb2_res = client.post(
        "/api/v1/campaigns/200/workbooks",
        json={"name": "Weekly COD Sheet", "target_kind": "lab"},
    )
    assert wb2_res.status_code == 201

    # List returns both workbooks for campaign 200
    listed = client.get("/api/v1/campaigns/200/workbooks").json()
    assert [w["name"] for w in listed] == ["Influent Probes", "Weekly COD Sheet"]

    # Patch local entity bindings on wb1
    wb1_id = wb1["campaign_workbook_id"]
    patched = client.patch(
        f"/api/v1/campaigns/200/workbooks/{wb1_id}",
        json={
            "config_json": {
                "entity_bindings": {"channels": {"DO_1": 701}},
                "default_campaign_id": 200,
                "default_channel_id": 701,
                "sync_mode": "drop_to_sync",
            }
        },
    )
    assert patched.status_code == 200
    assert patched.json()["config_json"]["entity_bindings"] == {"channels": {"DO_1": 701}}

    # Merge committed row hashes idempotently
    c1 = client.post(
        f"/api/v1/campaigns/200/workbooks/{wb1_id}/commits",
        json={"row_hashes": ["sha256:aaa", "sha256:bbb"]},
    )
    assert c1.status_code == 200
    assert c1.json()["added_count"] == 2
    assert c1.json()["skipped_count"] == 0
    assert c1.json()["committed_hashes"] == ["sha256:aaa", "sha256:bbb"]
    assert c1.json()["last_synced_at"] is not None

    c2 = client.post(
        f"/api/v1/campaigns/200/workbooks/{wb1_id}/commits",
        json={"row_hashes": ["sha256:bbb", "sha256:ccc"]},
    )
    assert c2.status_code == 200
    assert c2.json()["added_count"] == 1
    assert c2.json()["skipped_count"] == 1
    assert c2.json()["total_committed"] == 3
    assert c2.json()["committed_hashes"] == ["sha256:aaa", "sha256:bbb", "sha256:ccc"]


def test_campaign_workbook_role_enforcement(env):
    client, store = env
    # Org 1 member creates workbook on campaign 100
    store.active_user = _user(user_id=10, org_id=1, role="member")
    wb_id = client.post(
        "/api/v1/campaigns/100/workbooks",
        json={"name": "Shared Campaign Sheet", "target_kind": "lab"},
    ).json()["campaign_workbook_id"]

    # Assign guest roles in Campaign 100
    store.campaign_roles[(100, 50)] = "viewer"
    store.campaign_roles[(100, 51)] = "editor"
    store.campaign_roles[(100, 12)] = "admin"

    # Unrelated guest (user 52, no role in campaign 100) gets 404
    store.active_user = _user(user_id=52, org_id=1, role="guest")
    assert client.get("/api/v1/campaigns/100/workbooks").status_code == 404

    # Campaign viewer (guest 50) can read, CANNOT create, patch, commit, or delete
    store.active_user = _user(user_id=50, org_id=1, role="guest")
    assert client.get("/api/v1/campaigns/100/workbooks").status_code == 200
    assert client.get(f"/api/v1/campaigns/100/workbooks/{wb_id}").status_code == 200
    assert client.post("/api/v1/campaigns/100/workbooks", json={"name": "Nope", "target_kind": "lab"}).status_code == 403
    assert client.patch(f"/api/v1/campaigns/100/workbooks/{wb_id}", json={"name": "Nope"}).status_code == 403
    assert client.post(f"/api/v1/campaigns/100/workbooks/{wb_id}/commits", json={"row_hashes": ["h1"]}).status_code == 403
    assert client.delete(f"/api/v1/campaigns/100/workbooks/{wb_id}").status_code == 403

    # Campaign editor (guest 51) can read, create, edit, commit; cannot delete someone else's workbook
    store.active_user = _user(user_id=51, org_id=1, role="guest")
    assert client.patch(f"/api/v1/campaigns/100/workbooks/{wb_id}", json={"description": "Edited by collaborator"}).status_code == 200
    assert client.post(f"/api/v1/campaigns/100/workbooks/{wb_id}/commits", json={"row_hashes": ["h1"]}).status_code == 200
    assert client.delete(f"/api/v1/campaigns/100/workbooks/{wb_id}").status_code == 403

    # Editor CAN create and delete their own workbook
    own_wb = client.post("/api/v1/campaigns/100/workbooks", json={"name": "Editor Own", "target_kind": "event"})
    assert own_wb.status_code == 201
    own_id = own_wb.json()["campaign_workbook_id"]
    assert client.delete(f"/api/v1/campaigns/100/workbooks/{own_id}").status_code == 204

    # Campaign admin (member 12) CAN delete another user's workbook
    store.active_user = _user(user_id=12, org_id=1, role="member")
    assert client.delete(f"/api/v1/campaigns/100/workbooks/{wb_id}").status_code == 204
