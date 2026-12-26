"""The API's endpoints on PostgreSQL: every read answers, and a write path runs end to end.

These exercise the SQL assembled at run time, which the statement sweep cannot
prepare on its own.
"""

from __future__ import annotations

import uuid

import pytest

pytest.importorskip("psycopg")
pytestmark = pytest.mark.no_auth_override

from fastapi.testclient import TestClient  # noqa: E402

from api.main import app  # noqa: E402
from api.v1.services.auth_service import AuthService  # noqa: E402


@pytest.fixture
def admin(api_db, pg_owner):
    """An organization with one site and an admin account: the admin's request headers."""
    tag = uuid.uuid4().hex[:8]
    org_id = pg_owner.execute(
        'INSERT INTO "dbo"."Organization" ("Name") VALUES (%s) RETURNING "Organization_ID"', (f"ep-{tag}",)
    ).fetchone()[0]
    pg_owner.execute('INSERT INTO "dbo"."Site" ("Name", "OrgId") VALUES (%s, %s)', (f"ep-site-{tag}", org_id))
    email = f"admin-{tag}@endpoints.test"
    user_id = pg_owner.execute(
        'INSERT INTO "dbo"."UserAccount" ("Email", "FirstName", "LastName", "PasswordHash")'
        ' VALUES (%s, %s, %s, %s) RETURNING "UserAccount_ID"',
        (email, "Ada", "Admin", ""),
    ).fetchone()[0]
    person_id = pg_owner.execute(
        'INSERT INTO "dbo"."Person" ("FirstName", "LastName", "Email", "OrgId") VALUES (%s, %s, %s, %s)'
        ' RETURNING "Person_ID"',
        ("Ada", "Admin", email, org_id),
    ).fetchone()[0]
    pg_owner.execute(
        'INSERT INTO "dbo"."Membership" ("UserAccount_ID", "Organization_ID", "Person_ID", "Role")'
        " VALUES (%s, %s, %s, 'admin')",
        (user_id, org_id, person_id),
    )
    token = AuthService(None)._generate_token({"user_id": user_id, "email": email, "token_version": 0}, org_id)
    yield {"Authorization": f"Bearer {token}"}


def _parameterless_reads() -> list[str]:
    paths = app.openapi()["paths"]
    return sorted(path for path, operations in paths.items() if "get" in operations and "{" not in path)


def test_every_parameterless_read_answers_without_a_server_error(admin):
    failures = []
    with TestClient(app, raise_server_exceptions=False) as client:
        for path in _parameterless_reads():
            response = client.get(path, headers=admin)
            if response.status_code >= 500:
                failures.append(f"{path}: {response.status_code} {response.text[:200]}")
    assert failures == []


def test_a_site_is_created_patched_and_read_back(admin):
    name = f"ep-new-{uuid.uuid4().hex[:8]}"
    with TestClient(app) as client:
        created = client.post("/api/v1/sites", json={"name": name, "city": "Québec"}, headers=admin)
        assert created.status_code == 201, created.text
        site_id = created.json()["id"]

        patched = client.patch(f"/api/v1/sites/{site_id}", json={"description": "100% portable"}, headers=admin)
        assert patched.status_code == 200, patched.text

        read = client.get(f"/api/v1/sites/{site_id}", headers=admin).json()
    assert (read["name"], read["city"], read["description"]) == (name, "Québec", "100% portable")


def test_a_second_campaign_of_the_same_name_is_a_409_explaining_itself(admin):
    body = {"name": f"ep-campaign-{uuid.uuid4().hex[:8]}", "campaign_kind_id": 1}
    with TestClient(app) as client:
        assert client.post("/api/v1/campaigns", json=body, headers=admin).status_code == 201
        again = client.post("/api/v1/campaigns", json=body, headers=admin)
    assert again.status_code == 409
    assert again.json()["detail"] == "A campaign with this name already exists."


def test_lab_panel_sessions_paginate_and_update_last_entered_on_postgres(admin, pg_owner):
    tag = uuid.uuid4().hex[:8]
    row = pg_owner.execute(
        'SELECT p."Parameter_ID", pu."Unit_ID"'
        ' FROM "dbo"."Parameter" p'
        ' JOIN "dbo"."ParameterHasUnit" pu ON pu."Parameter_ID" = p."Parameter_ID"'
        ' WHERE p."ValueKind_ID" = 1'
        ' ORDER BY p."Parameter_ID", pu."Unit_ID"'
        ' LIMIT 1'
    ).fetchone()
    assert row is not None
    param_id, unit_id = int(row[0]), int(row[1])
    try:
        with TestClient(app) as client:
            sites = client.get("/api/v1/sites", headers=admin)
            assert sites.status_code == 200, sites.text
            site_id = sites.json()[0]["id"]

            sp_reply = client.post(
                f"/api/v1/sites/{site_id}/sampling-locations",
                json={"name": f"pg-sp-{tag}"},
                headers=admin,
            )
            assert sp_reply.status_code == 201, sp_reply.text
            sp_id = sp_reply.json()["id"]

            lab_reply = client.post(
                "/api/v1/ingest/lookup/laboratories",
                json={"name": f"pg-lab-{tag}"},
                headers=admin,
            )
            assert lab_reply.status_code == 201, lab_reply.text
            lab_id = lab_reply.json()["laboratory_id"]

            camp_reply = client.post(
                "/api/v1/campaigns",
                json={"name": f"pg-camp-{tag}", "campaign_kind_id": 1},
                headers=admin,
            )
            assert camp_reply.status_code == 201, camp_reply.text
            camp_id = camp_reply.json()["campaign_id"]

            series_reply = client.post(
                "/api/v1/ingest/lab/analysis-series",
                json={
                    "name": f"pg-series-{tag}",
                    "parameter_id": param_id,
                    "sampling_point_id": sp_id,
                    "unit_id": unit_id,
                    "value_kind_id": 1,
                    "laboratory_id": lab_id,
                },
                headers=admin,
            )
            assert series_reply.status_code == 201, series_reply.text
            series_id = series_reply.json()["analysis_series_id"]

            panel_reply = client.post(
                "/api/v1/ingest/lab/templates",
                json={"name": f"pg-panel-{tag}", "series_ids": [series_id]},
                headers=admin,
            )
            assert panel_reply.status_code == 201, panel_reply.text
            panel_id = panel_reply.json()["lab_panel_id"]

            before = client.get("/api/v1/ingest/lab/templates", headers=admin).json()
            assert (
                next(p for p in before if p["lab_panel_id"] == panel_id)["last_entered_at"]
                is None
            )

            exp_ids = []
            for idx, when in enumerate(
                (
                    "2026-05-01T10:00:00Z",
                    "2026-05-08T10:00:00Z",
                    "2026-05-15T10:00:00Z",
                ),
                start=1,
            ):
                r = client.post(
                    "/api/v1/ingest/lab",
                    json={
                        "name": f"pg-run-{idx}-{tag}",
                        "experiment_datetime": when,
                        "campaign_id": camp_id,
                        "lab_panel_id": panel_id,
                        "samples": [
                            {
                                "sampling_point_id": sp_id,
                                "sample_datetime_start": when,
                                "identifier": f"B-{idx}",
                            }
                        ],
                        "measurements": [
                            {
                                "analysis_series_id": series_id,
                                "parameter_id": param_id,
                                "sampling_point_id": sp_id,
                                "unit_id": unit_id,
                                "value_kind_id": 1,
                                "series_name": f"pg-series-{tag}",
                                "sample_index": 0,
                                "value": float(idx * 10),
                                "laboratory_id": lab_id,
                                "procedure_id": 1,
                            }
                        ],
                    },
                    headers=admin,
                )
                assert r.status_code == 201, r.text
                exp_ids.append(r.json()["lab_experiment_id"])

            listed = client.get("/api/v1/ingest/lab/templates", headers=admin).json()
            panel = next(p for p in listed if p["lab_panel_id"] == panel_id)
            assert panel["last_entered_at"] == "2026-05-15T10:00:00Z"

            p1 = client.get(
                f"/api/v1/ingest/lab/templates/{panel_id}/sessions",
                params={"limit": 2, "offset": 0},
                headers=admin,
            )
            p2 = client.get(
                f"/api/v1/ingest/lab/templates/{panel_id}/sessions",
                params={"limit": 2, "offset": 2},
                headers=admin,
            )
            assert p1.status_code == 200, p1.text
            assert p2.status_code == 200, p2.text
            body1, body2 = p1.json(), p2.json()
            assert body1["total"] == 3 and body2["total"] == 3
            assert [
                s["lab_experiment_id"] for s in body1["sessions"] + body2["sessions"]
            ] == list(reversed(exp_ids))
            newest = body1["sessions"][0]
            assert newest["campaign_name"] == f"pg-camp-{tag}"
            assert newest["samples"][0]["results"][0]["value"] == 30.0
            assert newest["samples"][0]["results"][0]["laboratory_name"] == f"pg-lab-{tag}"
            assert newest["samples"][0]["results"][0]["procedure_id"] == 1

            bad_panel = client.post(
                "/api/v1/ingest/lab",
                json={
                    "name": f"pg-bad-panel-{tag}",
                    "experiment_datetime": "2026-05-20T10:00:00Z",
                    "lab_panel_id": 987654321,
                    "samples": [
                        {
                            "sampling_point_id": sp_id,
                            "sample_datetime_start": "2026-05-20T10:00:00Z",
                            "identifier": "B-BAD",
                        }
                    ],
                    "measurements": [
                        {
                            "analysis_series_id": series_id,
                            "parameter_id": param_id,
                            "sampling_point_id": sp_id,
                            "unit_id": unit_id,
                            "value_kind_id": 1,
                            "series_name": f"pg-series-{tag}",
                            "sample_index": 0,
                            "value": 1.0,
                        }
                    ],
                },
                headers=admin,
            )
            assert bad_panel.status_code == 404
    finally:
        for table in (
            "Value",
            "Observation",
            "LabAnalysis",
            "Sample",
            "LabExperiment",
            "LabPanelSeries",
            "LabPanel",
            "AnalysisSeries",
            "Stream",
            "CampaignMembership",
            "CampaignSamplingLocation",
            "CampaignStream",
            "Campaign",
            "Laboratory",
            "SamplingPoint",
        ):
            pg_owner.execute(f'DELETE FROM "dbo"."{table}" WHERE TRUE')
