"""Real-database tenancy tests for lab sheet history, last-entered timestamps, and panel validation."""

from __future__ import annotations

import io
import json
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from api import database
from api.config import settings
from api.main import app
from tests.demo_install import DEMO_ADMIN

pytestmark = pytest.mark.no_auth_override

AMMONIUM, MG_PER_L = 11, 1
FLOC_MORPHOLOGY = 16
BASE_TIME = datetime(2032, 3, 1, 8, 0, tzinfo=timezone.utc)


def _png(shade: int) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (shade, 20, 30)).save(buf, "PNG")
    return buf.getvalue()


class _SheetFixture:
    def __init__(
        self, client: TestClient, headers: dict[str, str], org: int, upload_root: Path
    ) -> None:
        self.client = client
        self.headers = headers
        self.org = org
        self.upload_root = upload_root
        self.tag = uuid.uuid4().hex[:8]
        self._step = 0

        self.laboratory_id = self._post(
            "/api/v1/ingest/lookup/laboratories", {"name": f"sheet-lab-{self.tag}"}
        )["laboratory_id"]
        self.procedure_id = self._post(
            "/api/v1/vocab/procedures", {"procedure_name": f"SOP-{self.tag}"}
        )["procedure_id"]
        self.analyst_id = self._post(
            "/api/v1/persons/",
            {"first_name": "Marie", "last_name": f"Curie-{self.tag}"},
        )["person_id"]
        self.campaign_id = self._post(
            "/api/v1/campaigns",
            {
                "name": f"Campaign-{self.tag}",
                "campaign_kind_id": 1,
                "start_date": "2032-01-01T00:00:00Z",
            },
        )["campaign_id"]

        db = database.get_connection(self.org)
        cur = db.cursor()
        site_id = cur.execute(
            "SELECT Site_ID FROM dbo.Site ORDER BY Site_ID OFFSET 0 ROWS FETCH NEXT 1 ROWS ONLY"
        ).fetchone()[0]
        self.point_id = int(
            cur.execute(
                "INSERT INTO dbo.SamplingPoint (Site_ID, SamplingPoint)"
                " OUTPUT INSERTED.SamplingPoint_ID VALUES (?, ?)",
                site_id,
                f"sp-{self.tag}",
            ).fetchone()[0]
        )
        self.equipment_id = int(
            cur.execute(
                "INSERT INTO dbo.Equipment (Identifier)"
                " OUTPUT INSERTED.Equipment_ID VALUES (?)",
                f"inst-{self.tag}",
            ).fetchone()[0]
        )
        self.picture_unit = int(
            cur.execute("SELECT Unit_ID FROM dbo.Unit WHERE Unit = N'-'").fetchone()[0]
        )
        self.quality_code_id = int(
            cur.execute(
                "SELECT QualityCode_ID FROM dbo.QualityCode ORDER BY QualityCode_ID"
                " OFFSET 0 ROWS FETCH NEXT 1 ROWS ONLY"
            ).fetchone()[0]
        )
        self.sample_kind_id = int(
            cur.execute(
                "SELECT SampleKind_ID FROM dbo.SampleKind WHERE Name = N'Field'"
            ).fetchone()[0]
        )
        self.collection_kind_id = int(
            cur.execute(
                "SELECT SampleCollectionKind_ID FROM dbo.SampleCollectionKind"
                " ORDER BY SampleCollectionKind_ID OFFSET 0 ROWS FETCH NEXT 1 ROWS ONLY"
            ).fetchone()[0]
        )
        db.commit()
        db.close()

        self.scalar_series_id = self._post(
            "/api/v1/ingest/lab/analysis-series",
            {
                "name": f"NH4-{self.tag}",
                "parameter_id": AMMONIUM,
                "sampling_point_id": self.point_id,
                "unit_id": MG_PER_L,
                "value_kind_id": 1,
                "laboratory_id": self.laboratory_id,
            },
        )["analysis_series_id"]
        self.image_series_id = self._post(
            "/api/v1/ingest/lab/analysis-series",
            {
                "name": f"Floc-{self.tag}",
                "parameter_id": FLOC_MORPHOLOGY,
                "sampling_point_id": self.point_id,
                "unit_id": self.picture_unit,
                "value_kind_id": 4,
                "laboratory_id": self.laboratory_id,
            },
        )["analysis_series_id"]

        self.panel_id = self._post(
            "/api/v1/ingest/lab/templates",
            {
                "name": f"Weekly Sheet {self.tag}",
                "description": "Routine bench sheet",
                "series_ids": [self.scalar_series_id, self.image_series_id],
            },
        )["lab_panel_id"]

    def _post(self, path: str, body: dict) -> dict:
        reply = self.client.post(path, json=body, headers=self.headers)
        assert reply.status_code in (200, 201), reply.text
        return reply.json()

    def next_time(self, *, days: int = 0, minutes: int | None = None) -> datetime:
        self._step += 1
        offset = int(self.tag, 16) % 50_000
        m = self._step if minutes is None else minutes
        return BASE_TIME + timedelta(days=days, minutes=offset * 10 + m)

    def send_session(self, payload: dict, images: list[bytes] | None = None):
        files = [
            ("images", (f"img{i}.png", raw, "image/png"))
            for i, raw in enumerate(images or [])
        ]
        return self.client.post(
            "/api/v1/ingest/lab-session",
            data={"payload": json.dumps(payload)},
            files=files or None,
            headers=self.headers,
        )


@pytest.fixture
def sheet(odbc_str, demo_org, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "images"))
    with TestClient(app, raise_server_exceptions=False) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"email": DEMO_ADMIN["email"], "password": DEMO_ADMIN["password"]},
        )
        assert login.status_code == 200, login.text
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        yield _SheetFixture(client, headers, demo_org, tmp_path)


def test_panel_history_pagination_ordering_metadata_and_last_entered(sheet):
    # Before any sessions: last_entered_at is None, history is empty
    listed = sheet.client.get("/api/v1/ingest/lab/templates", headers=sheet.headers)
    assert listed.status_code == 200, listed.text
    panel_row = next(p for p in listed.json() if p["lab_panel_id"] == sheet.panel_id)
    assert panel_row["last_entered_at"] is None

    detail = sheet.client.get(
        f"/api/v1/ingest/lab/templates/{sheet.panel_id}", headers=sheet.headers
    )
    assert detail.status_code == 200, detail.text
    assert detail.json()["last_entered_at"] is None

    empty_page = sheet.client.get(
        f"/api/v1/ingest/lab/templates/{sheet.panel_id}/sessions",
        headers=sheet.headers,
    )
    assert empty_page.status_code == 200, empty_page.text
    assert empty_page.json() == {
        "lab_panel_id": sheet.panel_id,
        "total": 0,
        "limit": 20,
        "offset": 0,
        "sessions": [],
    }

    # Unlinked session must never appear in this panel's history
    unlinked_dt = sheet.next_time(days=99)
    unlinked_reply = sheet.client.post(
        "/api/v1/ingest/lab",
        json={
            "name": f"Unlinked-{sheet.tag}",
            "experiment_datetime": unlinked_dt.isoformat(),
            "samples": [
                {
                    "sampling_point_id": sheet.point_id,
                    "sample_datetime_start": sheet.next_time().isoformat(),
                    "identifier": "U-1",
                }
            ],
            "measurements": [
                {
                    "analysis_series_id": sheet.scalar_series_id,
                    "parameter_id": AMMONIUM,
                    "sampling_point_id": sheet.point_id,
                    "unit_id": MG_PER_L,
                    "value_kind_id": 1,
                    "series_name": "NH4",
                    "sample_index": 0,
                    "value": 99.0,
                }
            ],
        },
        headers=sheet.headers,
    )
    assert unlinked_reply.status_code == 201, unlinked_reply.text

    # Record 5 sessions for the panel (sessions 4 and 5 share the same timestamp
    # to prove deterministic tie-breaking by LabExperiment_ID DESC).
    created_ids: list[int] = []
    shared_newest_dt = sheet.next_time(days=10)
    session_dts = [
        sheet.next_time(days=1),
        sheet.next_time(days=2),
        sheet.next_time(days=5),
        shared_newest_dt,
        shared_newest_dt,
    ]
    for idx, exp_dt in enumerate(session_dts, start=1):
        sample_start = sheet.next_time(days=idx)
        sample_end = sample_start + timedelta(minutes=15)
        analysis_dt = exp_dt + timedelta(minutes=30)
        payload = {
            "name": f"Run-{idx}-{sheet.tag}",
            "experiment_datetime": exp_dt.isoformat(),
            "campaign_id": sheet.campaign_id,
            "created_by_person_id": sheet.analyst_id,
            "description": f"Notes for run {idx}",
            "lab_panel_id": sheet.panel_id,
            "samples": [
                {
                    "sampling_point_id": sheet.point_id,
                    "sample_datetime_start": sample_start.isoformat(),
                    "sample_datetime_end": sample_end.isoformat(),
                    "sample_kind_id": sheet.sample_kind_id,
                    "sample_collection_kind_id": sheet.collection_kind_id,
                    "identifier": f"B-{idx}",
                }
            ],
            "measurements": [
                {
                    "analysis_series_id": sheet.scalar_series_id,
                    "parameter_id": AMMONIUM,
                    "sampling_point_id": sheet.point_id,
                    "unit_id": MG_PER_L,
                    "value_kind_id": 1,
                    "series_name": f"NH4-{sheet.tag}",
                    "sample_index": 0,
                    "value": round(10.0 + idx * 1.5, 2),
                    "replicate": 1,
                    "laboratory_id": sheet.laboratory_id,
                    "procedure_id": sheet.procedure_id,
                    "analyst_person_id": sheet.analyst_id,
                    "equipment_id": sheet.equipment_id,
                    "analysis_datetime": analysis_dt.isoformat(),
                    "quality_code_id": sheet.quality_code_id,
                    "notes": f"run {idx} ok",
                },
                {
                    "analysis_series_id": sheet.scalar_series_id,
                    "parameter_id": AMMONIUM,
                    "sampling_point_id": sheet.point_id,
                    "unit_id": MG_PER_L,
                    "value_kind_id": 1,
                    "series_name": f"NH4-{sheet.tag}",
                    "sample_index": 0,
                    "value": round(10.2 + idx * 1.5, 2),
                    "replicate": 2,
                    "laboratory_id": sheet.laboratory_id,
                    "procedure_id": sheet.procedure_id,
                    "analyst_person_id": sheet.analyst_id,
                    "equipment_id": sheet.equipment_id,
                    "analysis_datetime": analysis_dt.isoformat(),
                },
            ],
        }
        if idx == 5:
            payload["pictures"] = [
                {
                    "analysis_series_id": sheet.image_series_id,
                    "image_index": 0,
                    "sample_index": 0,
                    "laboratory_id": sheet.laboratory_id,
                    "procedure_id": sheet.procedure_id,
                    "analyst_person_id": sheet.analyst_id,
                    "equipment_id": sheet.equipment_id,
                    "analysis_datetime": analysis_dt.isoformat(),
                }
            ]
            reply = sheet.send_session(payload, [_png(100)])
        else:
            # Mix JSON /ingest/lab and multipart /ingest/lab-session
            if idx % 2 == 0:
                reply = sheet.client.post(
                    "/api/v1/ingest/lab", json=payload, headers=sheet.headers
                )
            else:
                reply = sheet.send_session(payload)
        assert reply.status_code == 201, reply.text
        created_ids.append(reply.json()["lab_experiment_id"])

    # last_entered_at matches the newest session on both list and detail endpoints
    expected_last = shared_newest_dt.isoformat().replace("+00:00", "Z")
    listed = sheet.client.get("/api/v1/ingest/lab/templates", headers=sheet.headers).json()
    panel_row = next(p for p in listed if p["lab_panel_id"] == sheet.panel_id)
    assert panel_row["last_entered_at"] == expected_last

    detail = sheet.client.get(
        f"/api/v1/ingest/lab/templates/{sheet.panel_id}", headers=sheet.headers
    ).json()
    assert detail["last_entered_at"] == expected_last

    # Paginate 2 at a time across all 5 sessions
    p1 = sheet.client.get(
        f"/api/v1/ingest/lab/templates/{sheet.panel_id}/sessions",
        params={"limit": 2, "offset": 0},
        headers=sheet.headers,
    )
    p2 = sheet.client.get(
        f"/api/v1/ingest/lab/templates/{sheet.panel_id}/sessions",
        params={"limit": 2, "offset": 2},
        headers=sheet.headers,
    )
    p3 = sheet.client.get(
        f"/api/v1/ingest/lab/templates/{sheet.panel_id}/sessions",
        params={"limit": 2, "offset": 4},
        headers=sheet.headers,
    )
    p4 = sheet.client.get(
        f"/api/v1/ingest/lab/templates/{sheet.panel_id}/sessions",
        params={"limit": 2, "offset": 6},
        headers=sheet.headers,
    )
    for resp in (p1, p2, p3, p4):
        assert resp.status_code == 200, resp.text
        assert resp.json()["total"] == 5

    all_ids = [
        s["lab_experiment_id"]
        for resp in (p1, p2, p3, p4)
        for s in resp.json()["sessions"]
    ]
    assert all_ids == list(reversed(created_ids))
    assert p4.json()["sessions"] == []

    # Inspect full fidelity of the newest session (Run 5)
    newest = p1.json()["sessions"][0]
    assert newest["name"] == f"Run-5-{sheet.tag}"
    assert newest["campaign_id"] == sheet.campaign_id
    assert newest["campaign_name"] == f"Campaign-{sheet.tag}"
    assert newest["created_by_person_id"] == sheet.analyst_id
    assert newest["created_by_name"] == f"Marie Curie-{sheet.tag}"
    assert newest["description"] == "Notes for run 5"

    assert len(newest["samples"]) == 1
    sample = newest["samples"][0]
    assert sample["sampling_point_id"] == sheet.point_id
    assert sample["sampling_point_name"] == f"sp-{sheet.tag}"
    assert sample["identifier"] == "B-5"
    assert sample["sample_kind_id"] == sheet.sample_kind_id
    assert sample["sample_kind_name"] == "Field"
    assert sample["sample_collection_kind_id"] == sheet.collection_kind_id
    assert sample["sample_datetime_end"] is not None

    results = sample["results"]
    assert len(results) == 3
    scalar_results = [r for r in results if r["value_kind_id"] == 1]
    image_results = [r for r in results if r["value_kind_id"] == 4]
    assert [r["replicate"] for r in scalar_results] == [1, 2]
    assert [r["value"] for r in scalar_results] == [17.5, 17.7]
    r0 = scalar_results[0]
    assert r0["parameter_name"]
    assert r0["unit_symbol"] == "mg/L"
    assert r0["quality_code_id"] == sheet.quality_code_id
    assert r0["quality_code_name"]
    assert r0["laboratory_id"] == sheet.laboratory_id
    assert r0["laboratory_name"] == f"sheet-lab-{sheet.tag}"
    assert r0["procedure_id"] == sheet.procedure_id
    assert r0["procedure_name"] == f"SOP-{sheet.tag}"
    assert r0["analyst_person_id"] == sheet.analyst_id
    assert r0["analyst_name"] == f"Marie Curie-{sheet.tag}"
    assert r0["equipment_id"] == sheet.equipment_id
    assert r0["equipment_name"] == f"inst-{sheet.tag}"
    assert r0["notes"] == "run 5 ok"

    assert len(image_results) == 1
    assert image_results[0]["image_count"] == 1
    assert image_results[0]["value_summary"] == "1 image"


def test_panel_history_and_ingest_refuse_missing_and_cross_org_panels(sheet, two_orgs):
    # Nonexistent panel -> 404 on sessions endpoint
    missing_id = 987654321
    resp = sheet.client.get(
        f"/api/v1/ingest/lab/templates/{missing_id}/sessions",
        headers=sheet.headers,
    )
    assert resp.status_code == 404

    # Nonexistent lab_panel_id -> 404 on both /ingest/lab and /ingest/lab-session
    bad_payload = {
        "name": f"BadPanel-{sheet.tag}",
        "experiment_datetime": sheet.next_time().isoformat(),
        "lab_panel_id": missing_id,
        "samples": [
            {
                "sampling_point_id": sheet.point_id,
                "sample_datetime_start": sheet.next_time().isoformat(),
                "identifier": "X-1",
            }
        ],
        "measurements": [
            {
                "analysis_series_id": sheet.scalar_series_id,
                "parameter_id": AMMONIUM,
                "sampling_point_id": sheet.point_id,
                "unit_id": MG_PER_L,
                "value_kind_id": 1,
                "series_name": "NH4",
                "sample_index": 0,
                "value": 5.0,
            }
        ],
    }
    r_json = sheet.client.post("/api/v1/ingest/lab", json=bad_payload, headers=sheet.headers)
    assert r_json.status_code == 404, r_json.text
    r_multi = sheet.send_session(bad_payload)
    assert r_multi.status_code == 404, r_multi.text

    # Cross-org panel created in org_b -> invisible to demo_org (404 on both read and ingest)
    org_b, _ = two_orgs["b"]
    conn_b = database.get_connection(org_b)
    cur_b = conn_b.cursor()
    foreign_panel_id = int(
        cur_b.execute(
            "INSERT INTO dbo.LabPanel (Name) OUTPUT INSERTED.LabPanel_ID VALUES (?)",
            f"foreign-panel-{sheet.tag}",
        ).fetchone()[0]
    )
    conn_b.commit()
    try:
        r_hist = sheet.client.get(
            f"/api/v1/ingest/lab/templates/{foreign_panel_id}/sessions",
            headers=sheet.headers,
        )
        assert r_hist.status_code == 404

        cross_payload = {**bad_payload, "lab_panel_id": foreign_panel_id}
        assert (
            sheet.client.post(
                "/api/v1/ingest/lab", json=cross_payload, headers=sheet.headers
            ).status_code
            == 404
        )
        assert sheet.send_session(cross_payload).status_code == 404
    finally:
        cur_b.execute("DELETE FROM dbo.LabPanel WHERE LabPanel_ID = ?", foreign_panel_id)
        conn_b.commit()
        conn_b.close()
