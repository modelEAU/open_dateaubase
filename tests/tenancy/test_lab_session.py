"""A lab session — results and pictures — through the API, against the real database.

Each test works on its own laboratory, sampling-point times and experiment name,
so what one test writes never touches the series or samples of another.
"""

from __future__ import annotations

import io
import json
import uuid
from contextlib import contextmanager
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
BASE_TIME = datetime(2031, 1, 1, 8, 0, tzinfo=timezone.utc)


def _png(shade: int) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (shade, 10, 10)).save(buf, "PNG")
    return buf.getvalue()


class Lab:
    """A fresh laboratory, two series of the demo organization and the calls a client makes."""

    def __init__(self, client: TestClient, headers: dict, org: int, upload_root: Path) -> None:
        self.client, self.headers, self.org, self.upload_root = client, headers, org, upload_root
        self.tag = uuid.uuid4().hex[:8]
        self._minute = 0
        self.laboratory = self._post("/api/v1/ingest/lookup/laboratories", {"name": f"lab-{self.tag}"})["laboratory_id"]
        db = self.db()
        cur = db.cursor()
        site = cur.execute("SELECT TOP 1 Site_ID FROM dbo.Site ORDER BY Site_ID").fetchone()[0]
        self.point, self.other_point, self.third_point = (
            cur.execute(
                "INSERT INTO dbo.SamplingPoint (Site_ID, SamplingPoint) OUTPUT INSERTED.SamplingPoint_ID VALUES (?, ?)",
                site,
                f"point-{n}-{self.tag}",
            ).fetchone()[0]
            for n in range(3)
        )
        db.commit()
        self.picture_unit = cur.execute("SELECT Unit_ID FROM dbo.Unit WHERE Unit = N'-'").fetchone()[0]
        db.close()
        self.numbers = self.series("numbers", AMMONIUM, MG_PER_L, 1, laboratory=self.laboratory)
        self.pictures = self.series("pictures", FLOC_MORPHOLOGY, self.picture_unit, 4, laboratory=self.laboratory)

    def db(self):
        return database.get_connection(self.org)

    def _post(self, path: str, body: dict) -> dict:
        reply = self.client.post(path, json=body, headers=self.headers)
        assert reply.status_code in (200, 201), reply.text
        return reply.json()

    def series(self, name, parameter, unit, kind, *, laboratory, point=None) -> int:
        return self._post(
            "/api/v1/ingest/lab/analysis-series",
            {
                "name": f"{name}-{self.tag}-{laboratory}",
                "parameter_id": parameter,
                "sampling_point_id": point or self.point,
                "unit_id": unit,
                "value_kind_id": kind,
                "laboratory_id": laboratory,
            },
        )["analysis_series_id"]

    def time(self) -> str:
        """A sample time no other test uses."""
        self._minute += 1
        offset = int(self.tag, 16) % 100_000
        return (BASE_TIME + timedelta(minutes=offset * 10 + self._minute)).isoformat()

    def sample(self, label: str | None = None, **extra) -> dict:
        return {"sampling_point_id": self.point, "sample_datetime_start": self.time(), "identifier": label, **extra}

    def number(self, series_id: int, index: int, value: float = 1.5, **extra) -> dict:
        return {
            "analysis_series_id": series_id,
            "parameter_id": AMMONIUM,
            "sampling_point_id": self.point,
            "unit_id": MG_PER_L,
            "value_kind_id": 1,
            "series_name": "numbers",
            "sample_index": index,
            "value": value,
            **extra,
        }

    def picture(self, index_of_file: int, *, sample_index: int | None = 0, **extra) -> dict:
        item = {"analysis_series_id": self.pictures, "image_index": index_of_file, **extra}
        if "sample_id" not in extra:
            item["sample_index"] = sample_index
        return item

    def session(self, **fields) -> dict:
        return {"name": f"session-{self.tag}-{uuid.uuid4().hex[:4]}", "experiment_datetime": self.time(), **fields}

    def send(self, request: dict, pictures: list[bytes] | None = None):
        files = [("images", (f"p{i}.png", data, "image/png")) for i, data in enumerate(pictures or [])]
        return self.client.post(
            "/api/v1/ingest/lab-session", data={"payload": json.dumps(request)}, files=files or None, headers=self.headers
        )

    def count(self, table: str, where: str = "1 = 1", *args) -> int:
        db = self.db()
        value = db.cursor().execute(f"SELECT COUNT(*) FROM dbo.[{table}] WHERE {where}", *args).fetchone()[0]
        db.close()
        return value

    def rows(self, sql: str, *args) -> list[tuple]:
        db = self.db()
        found = [tuple(r) for r in db.cursor().execute(sql, *args).fetchall()]
        db.close()
        return found

    def files(self) -> list[Path]:
        return sorted(p for p in self.upload_root.rglob("*") if p.is_file())

    def experiment_samples(self, experiment: int) -> list[int]:
        return [
            r[0]
            for r in self.rows(
                "SELECT DISTINCT Sample_ID FROM dbo.LabAnalysis WHERE LabExperiment_ID = ? ORDER BY Sample_ID", experiment
            )
        ]


@pytest.fixture
def lab(odbc_str, demo_org, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "images"))
    with TestClient(app, raise_server_exceptions=False) as client:
        login = client.post("/api/v1/auth/login", json={"email": DEMO_ADMIN["email"], "password": DEMO_ADMIN["password"]})
        assert login.status_code == 200, login.text
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        yield Lab(client, headers, demo_org, tmp_path)


def test_results_and_pictures_in_one_session_make_one_sample_per_bottle(lab):
    request = lab.session(
        samples=[lab.sample("bottle-A"), lab.sample("bottle-B")],
        measurements=[lab.number(lab.numbers, 0, 4.2), lab.number(lab.numbers, 1, 5.1)],
        pictures=[lab.picture(0, sample_index=0), lab.picture(1, sample_index=0), lab.picture(2, sample_index=1)],
    )

    reply = lab.send(request, [_png(10), _png(60), _png(110)])

    assert reply.status_code == 201, reply.text
    experiment = reply.json()["lab_experiment_id"]
    assert reply.json()["rows_written"] == 5
    assert len(reply.json()["storage_paths"]) == 3
    assert len(lab.experiment_samples(experiment)) == 2, "the pictures of a bottle join its results"
    assert lab.count("LabExperiment", "LabExperiment_ID = ?", experiment) == 1
    assert lab.count("LabAnalysis", "LabExperiment_ID = ?", experiment) == 5
    assert lab.count("ValueImage", "LabAnalysis_ID IN (SELECT LabAnalysis_ID FROM dbo.LabAnalysis WHERE LabExperiment_ID = ?)", experiment) == 3
    assert len(lab.files()) == 3
    # The pictures of one bottle are numbered in the order they were given.
    assert lab.rows(
        "SELECT Replicate FROM dbo.LabAnalysis WHERE LabExperiment_ID = ? AND AnalysisSeries_ID = ? ORDER BY Replicate, LabAnalysis_ID",
        experiment,
        lab.pictures,
    ) == [(1,), (1,), (2,)]


def test_bottles_taken_at_the_same_time_stay_two_samples(lab):
    at = lab.time()
    request = lab.session(
        samples=[
            {"sampling_point_id": lab.point, "sample_datetime_start": at, "identifier": "A"},
            {"sampling_point_id": lab.point, "sample_datetime_start": at, "identifier": "B"},
        ],
        measurements=[lab.number(lab.numbers, 0), lab.number(lab.numbers, 1)],
    )

    reply = lab.send(request)

    assert reply.status_code == 201, reply.text
    assert len(lab.experiment_samples(reply.json()["lab_experiment_id"])) == 2


def test_a_bad_last_picture_leaves_no_row_and_no_file(lab):
    request = lab.session(
        samples=[lab.sample("A")],
        measurements=[lab.number(lab.numbers, 0)],
        pictures=[lab.picture(0), lab.picture(1)],
    )
    before = {t: lab.count(t) for t in ("LabExperiment", "Sample", "LabAnalysis", "Observation", "ValueImage")}

    reply = lab.send(request, [_png(20), b"not an image"])

    assert reply.status_code == 422, reply.text
    assert {t: lab.count(t) for t in before} == before
    assert lab.files() == []


def test_a_picture_rejected_after_files_were_written_removes_them(lab):
    # The last picture names a quality code that does not exist: the database
    # refuses it only once the earlier pictures are already on disk.
    request = lab.session(
        samples=[lab.sample("A")],
        measurements=[lab.number(lab.numbers, 0)],
        pictures=[lab.picture(0), lab.picture(1), lab.picture(2, quality_code_id=987654)],
    )
    before = {t: lab.count(t) for t in ("LabExperiment", "Sample", "LabAnalysis", "Observation", "ValueImage")}

    reply = lab.send(request, [_png(20), _png(40), _png(80)])

    assert reply.status_code == 409, reply.text
    assert {t: lab.count(t) for t in before} == before
    assert lab.files() == []


def test_a_failed_commit_removes_the_files(lab, monkeypatch):
    @contextmanager
    def failing_commit(conn):
        yield conn
        raise RuntimeError("commit failed")

    monkeypatch.setattr("api.v1.endpoints.ingest.transaction", failing_commit)
    request = lab.session(samples=[lab.sample("A")], pictures=[lab.picture(0)])

    reply = lab.send(request, [_png(33)])

    assert reply.status_code == 500
    assert lab.files() == []


def test_sending_a_new_session_twice_adds_nothing(lab):
    request = lab.session(
        samples=[lab.sample("A")],
        measurements=[lab.number(lab.numbers, 0)],
        pictures=[lab.picture(0)],
    )
    first = lab.send(request, [_png(5)])
    assert first.status_code == 201, first.text
    before = {t: lab.count(t) for t in ("LabExperiment", "Sample", "LabAnalysis", "Observation", "ValueImage")}
    files = lab.files()

    for _ in range(3):
        again = lab.send(request, [_png(5)])
        assert again.status_code == 409
        assert "already recorded" in again.json()["detail"]

    assert {t: lab.count(t) for t in before} == before
    assert lab.files() == files


def test_sending_the_same_results_and_pictures_into_a_session_twice_adds_nothing(lab):
    opened = lab.send(lab.session(samples=[lab.sample("seed")], measurements=[lab.number(lab.numbers, 0)]))
    experiment = opened.json()["lab_experiment_id"]
    append = {
        "experiment_id": experiment,
        "samples": [lab.sample("B")],
        "measurements": [lab.number(lab.numbers, 0, 7.0)],
        "pictures": [lab.picture(0)],
    }
    assert lab.send(append, [_png(70)]).status_code == 201
    before = {t: lab.count(t) for t in ("Sample", "LabAnalysis", "Observation", "ValueImage")}
    files = lab.files()

    for _ in range(2):
        again = lab.send(append, [_png(70)])
        assert again.status_code == 409
        assert again.json()["detail"]

    assert {t: lab.count(t) for t in before} == before
    assert lab.files() == files


def test_the_same_picture_for_a_sample_on_record_is_refused_in_plain_words(lab):
    opened = lab.send(lab.session(samples=[lab.sample("A")], measurements=[lab.number(lab.numbers, 0)]))
    experiment = opened.json()["lab_experiment_id"]
    (sample,) = lab.experiment_samples(experiment)
    pictures = {"experiment_id": experiment, "pictures": [lab.picture(0, sample_id=sample)]}
    assert lab.send(pictures, [_png(90)]).status_code == 201
    files = lab.files()

    again = lab.send(pictures, [_png(90)])

    assert again.status_code == 409
    assert "already recorded" in again.json()["detail"]
    assert lab.files() == files
    assert lab.count("ValueImage", "Sample_ID = ?", sample) == 1


def test_results_land_in_the_chosen_series_without_making_another(lab):
    series_before = lab.count("AnalysisSeries")
    request = lab.session(
        samples=[lab.sample("A")],
        measurements=[lab.number(lab.numbers, 0, 3.3)],  # states no laboratory
    )

    reply = lab.send(request)

    assert reply.status_code == 201, reply.text
    assert lab.count("AnalysisSeries") == series_before
    assert lab.rows(
        "SELECT la.AnalysisSeries_ID, la.Laboratory_ID FROM dbo.LabAnalysis la WHERE la.LabExperiment_ID = ?",
        reply.json()["lab_experiment_id"],
    ) == [(lab.numbers, lab.laboratory)]


def test_a_series_without_laboratory_keeps_the_laboratory_the_user_states(lab):
    unlabelled = lab.series("bare", AMMONIUM, MG_PER_L, 1, laboratory=None, point=lab.other_point)
    series_before = lab.count("AnalysisSeries")
    item = lab.number(unlabelled, 0, sampling_point_id=lab.other_point, laboratory_id=lab.laboratory)
    request = lab.session(
        samples=[{"sampling_point_id": lab.other_point, "sample_datetime_start": lab.time()}], measurements=[item]
    )

    reply = lab.send(request)

    assert reply.status_code == 201, reply.text
    assert lab.count("AnalysisSeries") == series_before
    assert lab.rows(
        "SELECT AnalysisSeries_ID, Laboratory_ID FROM dbo.LabAnalysis WHERE LabExperiment_ID = ?",
        reply.json()["lab_experiment_id"],
    ) == [(unlabelled, lab.laboratory)]


@pytest.mark.parametrize(
    "contradiction",
    [
        {"parameter_id": 12},
        {"unit_id": 2},
        {"sampling_point_id": -1},
        {"value_kind_id": 2},
        {"laboratory_id": -1},
    ],
)
def test_a_measurement_that_contradicts_its_series_is_refused(lab, contradiction):
    request = lab.session(samples=[lab.sample("A")], measurements=[lab.number(lab.numbers, 0, **contradiction)])
    before = lab.count("LabExperiment")

    reply = lab.send(request)

    assert reply.status_code == 422, reply.text
    assert "does not match" in reply.json()["detail"]
    assert lab.count("LabExperiment") == before


@pytest.fixture
def foreign_series(lab, two_orgs):
    """A lab series that belongs to another organization."""
    org_b, site_b = two_orgs["b"]
    conn = database.get_connection(org_b)
    cur = conn.cursor()
    point = cur.execute(
        "INSERT INTO dbo.SamplingPoint (Site_ID, SamplingPoint) OUTPUT INSERTED.SamplingPoint_ID VALUES (?, ?)",
        site_b,
        f"point-{lab.tag}",
    ).fetchone()[0]
    series = cur.execute("INSERT INTO dbo.Stream (StreamKind_ID) OUTPUT INSERTED.Stream_ID VALUES (2)").fetchone()[0]
    cur.execute(
        "INSERT INTO dbo.AnalysisSeries (Stream_ID, Name, Parameter_ID, SamplingPoint_ID, ValueKind_ID, Unit_ID)"
        " VALUES (?, ?, ?, ?, 1, ?)",
        series,
        "foreign",
        AMMONIUM,
        point,
        MG_PER_L,
    )
    conn.commit()
    yield series
    cur.execute("DELETE FROM dbo.AnalysisSeries WHERE Stream_ID = ?", series)
    cur.execute("DELETE FROM dbo.Stream WHERE Stream_ID = ?", series)
    cur.execute("DELETE FROM dbo.SamplingPoint WHERE SamplingPoint_ID = ?", point)
    conn.commit()
    conn.close()


def test_a_series_of_another_organization_is_refused(lab, foreign_series):
    request = lab.session(samples=[lab.sample("A")], measurements=[lab.number(foreign_series, 0)])
    before = lab.count("LabExperiment")

    reply = lab.send(request)

    assert reply.status_code == 404, reply.text
    assert lab.count("LabExperiment") == before
    picture = lab.session(
        samples=[lab.sample("B")], pictures=[{"analysis_series_id": foreign_series, "image_index": 0, "sample_index": 0}]
    )
    assert lab.send(picture, [_png(1)]).status_code == 404
    assert lab.files() == []


def test_pictures_and_results_can_be_added_to_a_session_one_after_the_other(lab):
    opened = lab.send(lab.session(samples=[lab.sample("A")], measurements=[lab.number(lab.numbers, 0)]))
    experiment = opened.json()["lab_experiment_id"]
    (sample,) = lab.experiment_samples(experiment)

    first = lab.send({"experiment_id": experiment, "pictures": [lab.picture(0, sample_id=sample)]}, [_png(15)])
    second = lab.send(
        {"experiment_id": experiment, "pictures": [lab.picture(0, sample_id=sample), lab.picture(1, sample_id=sample)]},
        [_png(45), _png(75)],
    )

    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text
    assert lab.rows(
        "SELECT Replicate FROM dbo.LabAnalysis WHERE LabExperiment_ID = ? AND AnalysisSeries_ID = ? ORDER BY Replicate",
        experiment,
        lab.pictures,
    ) == [(1,), (2,), (3,)]
    assert len(lab.files()) == 3
    assert len({p for p in lab.files()}) == 3, "no picture overwrites another"


def test_the_json_endpoint_takes_no_pictures(lab):
    request = lab.session(samples=[lab.sample("A")], pictures=[lab.picture(0)])

    reply = lab.client.post("/api/v1/ingest/lab", json=request, headers=lab.headers)

    assert reply.status_code == 422
    assert "lab-session" in reply.json()["detail"]


@pytest.mark.parametrize("files", [0, 2])
def test_every_file_belongs_to_exactly_one_picture(lab, files):
    request = lab.session(samples=[lab.sample("A")], pictures=[lab.picture(0)])

    reply = lab.send(request, [_png(i) for i in range(files)])

    assert reply.status_code == 422
    assert lab.files() == []


def test_the_laboratory_and_analysis_time_are_stored_on_every_analysis(lab):
    at = (BASE_TIME + timedelta(days=3)).isoformat()
    request = lab.session(
        samples=[lab.sample("A")],
        measurements=[lab.number(lab.numbers, 0, analysis_datetime=at, laboratory_id=lab.laboratory)],
        pictures=[lab.picture(0, analysis_datetime=at, laboratory_id=lab.laboratory)],
    )

    reply = lab.send(request, [_png(3)])

    assert reply.status_code == 201, reply.text
    stored = lab.rows(
        "SELECT AnalysisDateTime, Laboratory_ID FROM dbo.LabAnalysis WHERE LabExperiment_ID = ?",
        reply.json()["lab_experiment_id"],
    )
    assert {(t.replace(tzinfo=timezone.utc).isoformat(), lab_id) for t, lab_id in stored} == {(at, lab.laboratory)}


SPLIT_QUERY = Path(__file__).resolve().parents[2] / "scripts" / "maintenance" / "04_find_split_lab_series.sql"


def test_the_split_query_lists_series_that_differ_only_in_laboratory(lab):
    split = lab.series("split", AMMONIUM, MG_PER_L, 1, laboratory=None, point=lab.other_point)
    # An unlabelled series at another place has no labelled counterpart.
    lab.series("alone", AMMONIUM, MG_PER_L, 1, laboratory=None, point=lab.third_point)
    item = lab.number(split, 0, 1.0, sampling_point_id=lab.other_point)
    assert lab.send(
        lab.session(samples=[{"sampling_point_id": lab.other_point, "sample_datetime_start": lab.time()}], measurements=[item])
    ).status_code == 201
    labelled = lab.series("split-labelled", AMMONIUM, MG_PER_L, 1, laboratory=lab.laboratory, point=lab.other_point)
    item = lab.number(labelled, 0, 3.0, sampling_point_id=lab.other_point)
    assert lab.send(
        lab.session(samples=[{"sampling_point_id": lab.other_point, "sample_datetime_start": lab.time()}], measurements=[item])
    ).status_code == 201

    db = lab.db()
    cur = db.cursor()
    before = cur.execute("SELECT COUNT(*) FROM dbo.AnalysisSeries").fetchone()[0]
    cur.execute(SPLIT_QUERY.read_text(encoding="utf-8"))
    columns = [c[0] for c in cur.description]
    found = [dict(zip(columns, row)) for row in cur.fetchall()]
    after = cur.execute("SELECT COUNT(*) FROM dbo.AnalysisSeries").fetchone()[0]
    db.close()

    mine = [r for r in found if r["unlabelled_series_id"] == split]
    assert [(r["labelled_series_id"], r["laboratory"], r["unlabelled_analyses"], r["labelled_analyses"]) for r in mine] == [
        (labelled, f"lab-{lab.tag}", 1, 1)
    ]
    assert mine[0]["unlabelled_first_analysis"] is not None and mine[0]["labelled_last_analysis"] is not None
    assert all(r["unlabelled_series_id"] != lab.numbers for r in found)
    assert before == after, "the query repairs nothing"
