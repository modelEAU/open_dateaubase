"""A lab session — results and pictures — through the API, against the real database.

Each test works on its own laboratory, sampling-point times and experiment name,
so what one test writes never touches the series or samples of another.
"""

from __future__ import annotations

import contextlib
import io
import json
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
import pandas as pd
from fastapi.testclient import TestClient
from PIL import Image
from streamlit.testing.v1 import AppTest

from api import database
from api.config import settings
from api.main import app
from api.v1.schemas.ingestion import LabIngestRequest
from api.v1.repositories import value_repository
from api.v1.services import ingestion_service
from tests.demo_install import DEMO_ADMIN
from tests.paths import REPO_ROOT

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

    start = datetime.fromisoformat(append["samples"][0]["sample_datetime_start"])
    for _ in range(2):
        again = lab.send(append, [_png(70)])
        assert again.status_code == 409
        detail = again.json()["detail"]
        assert "'B'" in detail and f"{start:%Y-%m-%d %H:%M}" in detail and "nothing was added" in detail
        assert "replicate" not in detail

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
    assert f"lab experiment {experiment}" in again.json()["detail"], "it says where the picture is recorded"
    assert lab.files() == files
    assert lab.count("ValueImage", "Sample_ID = ?", sample) == 1

    elsewhere = lab.send(lab.session(pictures=[lab.picture(0, sample_id=sample)]), [_png(90)])

    assert elsewhere.status_code == 409
    assert f"lab experiment {experiment}" in elsewhere.json()["detail"]
    assert lab.files() == files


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


def test_a_bottle_recorded_with_its_label_only_in_the_description_is_not_recorded_again(lab):
    label, at = f"old-{lab.tag}", lab.time()
    db = lab.db()
    old = db.cursor().execute(
        "INSERT INTO dbo.Sample (SamplingPoint_ID, SampleDateTimeStart, Description)"
        " OUTPUT INSERTED.Sample_ID VALUES (?, ?, ?)",
        lab.point,
        datetime.fromisoformat(at).replace(tzinfo=None),
        label,
    ).fetchone()[0]
    db.commit()
    db.close()
    request = lab.session(
        samples=[{"sampling_point_id": lab.point, "sample_datetime_start": at, "identifier": label}],
        measurements=[lab.number(lab.numbers, 0)],
    )
    before = {t: lab.count(t) for t in ("LabExperiment", "Sample", "LabAnalysis")}

    again = lab.send(request)

    assert again.status_code == 409, again.text
    assert f"already recorded as sample {old}" in again.json()["detail"]
    assert {t: lab.count(t) for t in before} == before

    other_time = {**request["samples"][0], "sample_datetime_start": lab.time()}
    other_label = {**request["samples"][0], "identifier": f"new-{lab.tag}"}
    for sample in (other_time, other_label):
        assert lab.send(lab.session(samples=[sample], measurements=[lab.number(lab.numbers, 0)])).status_code == 201


def test_a_laboratory_the_caller_cannot_see_is_not_found(lab, two_orgs):
    org_b, _ = two_orgs["b"]
    conn = database.get_connection(org_b)
    foreign = conn.cursor().execute(
        "INSERT INTO dbo.Laboratory (Name) OUTPUT INSERTED.Laboratory_ID VALUES (?)", f"foreign-{lab.tag}"
    ).fetchone()[0]
    conn.commit()
    try:
        before = {t: lab.count(t) for t in ("LabExperiment", "Sample", "LabAnalysis")}
        for item in (
            {"measurements": [lab.number(lab.numbers, 0, laboratory_id=foreign)]},
            {"pictures": [lab.picture(0, laboratory_id=foreign)]},
        ):
            reply = lab.send(lab.session(samples=[lab.sample("A")], **item), [_png(2)] if "pictures" in item else None)

            assert reply.status_code == 404, reply.text
            assert reply.json()["detail"] == f"Laboratory {foreign} not found."
        assert {t: lab.count(t) for t in before} == before
        assert lab.files() == []
    finally:
        conn.cursor().execute("DELETE FROM dbo.Laboratory WHERE Laboratory_ID = ?", foreign)
        conn.commit()
        conn.close()


def test_a_visible_laboratory_other_than_the_series_is_a_contradiction(lab):
    other = lab._post("/api/v1/ingest/lookup/laboratories", {"name": f"lab2-{lab.tag}"})["laboratory_id"]
    request = lab.session(samples=[lab.sample("A")], measurements=[lab.number(lab.numbers, 0, laboratory_id=other)])

    reply = lab.send(request)

    assert reply.status_code == 422 and "does not match" in reply.json()["detail"]


def test_two_pictures_of_one_sample_sent_at_once_are_both_stored(lab, monkeypatch):
    opened = lab.send(lab.session(samples=[lab.sample("A")], measurements=[lab.number(lab.numbers, 0)]))
    experiment = opened.json()["lab_experiment_id"]
    (sample,) = lab.experiment_samples(experiment)
    first, second = lab.db(), lab.db()
    first_has_read, second_has_read = threading.Event(), threading.Event()
    real = value_repository.list_lab_replicates

    def read_then_meet(conn, **kwargs):
        """Each session reads the numbers taken, then waits for the other to have read them."""
        taken = real(conn, **kwargs)
        mine, other = (first_has_read, second_has_read) if conn is first else (second_has_read, first_has_read)
        mine.set()
        other.wait(timeout=2)
        return taken

    monkeypatch.setattr(value_repository, "list_lab_replicates", read_then_meet)
    outcome: dict[str, BaseException | None] = {}

    def append(name: str, conn, shade: int) -> None:
        request = LabIngestRequest(experiment_id=experiment, pictures=[lab.picture(0, sample_id=sample)])
        try:
            ingestion_service.ingest_lab(conn, request, [(f"{name}.png", _png(shade))])
            conn.commit()
            outcome[name] = None
        except BaseException as exc:  # noqa: BLE001 - reported to the test below
            conn.rollback()
            outcome[name] = exc

    threads = [threading.Thread(target=append, args=("a", first, 150))]
    threads[0].start()
    assert first_has_read.wait(timeout=30)
    threads.append(threading.Thread(target=append, args=("b", second, 160)))
    threads[1].start()
    for thread in threads:
        thread.join(timeout=60)
    first.close()
    second.close()

    assert outcome == {"a": None, "b": None}
    assert lab.rows(
        "SELECT Replicate FROM dbo.LabAnalysis WHERE LabExperiment_ID = ? AND AnalysisSeries_ID = ? ORDER BY Replicate",
        experiment,
        lab.pictures,
    ) == [(1,), (2,)]
    assert len(lab.files()) == 2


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


class _PageClient:
    """What the page's API client talks through: the real API, in process."""

    def __init__(self, client: TestClient, headers: dict) -> None:
        self.client, self.headers = client, headers

    def __enter__(self) -> "_PageClient":
        return self

    def __exit__(self, *_) -> None:
        return None

    def request(self, method: str, path: str, **kwargs):
        return self.client.request(method, f"/api/v1{path}", headers=self.headers, **kwargs)


def _fill_and_submit_the_page(lab: Lab, name: str, when: datetime) -> AppTest:
    """Open the lab page on the real API, fill in one bottle's number and picture, submit."""
    numbers = {
        "analysis_series_id": lab.numbers,
        "name": "numbers",
        "parameter_id": AMMONIUM,
        "sampling_point_id": lab.point,
        "unit_id": MG_PER_L,
        "value_kind_id": 1,
        "laboratory_id": lab.laboratory,
        "laboratory_name": f"lab-{lab.tag}",
    }
    pictures = {
        **numbers,
        "analysis_series_id": lab.pictures,
        "name": "pictures",
        "parameter_id": FLOC_MORPHOLOGY,
        "unit_id": lab.picture_unit,
        "value_kind_id": 4,
    }
    lookups = {
        "list_samples_lookup": [],
        "list_sampling_points_lookup": [{"sampling_point_id": lab.point, "label": "point"}],
        "list_campaigns_lookup": [],
        "list_parameters_lookup": [
            {"parameter_id": AMMONIUM, "parameter_name": "Ammonium", "value_kind_id": 1},
            {"parameter_id": FLOC_MORPHOLOGY, "parameter_name": "Floc", "value_kind_id": 4},
        ],
        "list_units_lookup": [
            {"unit_id": MG_PER_L, "unit": "mg/L"},
            {"unit_id": lab.picture_unit, "unit": "-"},
        ],
        "list_persons": [],
        "list_sample_collection_kinds": [],
        "list_sample_kind_lookup": [],
        "list_sample_material_kind_lookup": [],
        "list_equipment_lookup": [],
        "list_lab_panels": [],
        "list_analysis_series_lookup": [numbers, pictures],
        "list_lab_experiments_lookup": [],
        "list_quality_codes": [],
        "list_laboratories_lookup": [{"laboratory_id": lab.laboratory, "name": f"lab-{lab.tag}"}],
    }
    with patch("app.api_client._get_client", return_value=_PageClient(lab.client, lab.headers)):
        with contextlib.ExitStack() as stack:
            for fn, value in lookups.items():
                stack.enter_context(patch(f"app.api_client.{fn}", return_value=value))
            at = AppTest.from_file(str(REPO_ROOT / "app" / "pages" / "lab_ingest.py"), default_timeout=20)
            at.session_state["lab_session"] = {
                "mode": "new",
                "template_id": None,
                "experiment_id": None,
                "name": name,
                "campaign_id": None,
                "datetime": when,
                "description": "",
                "created_by_person_id": None,
                "laboratory_id": None,
                "analysis_datetime": None,
                "series": [numbers, pictures],
            }
            at.session_state["lab_exp_tz"] = "UTC"
            at.session_state[f"lab_grid_seed_{lab.point}"] = pd.DataFrame(
                [
                    {
                        "sample_label": "bottle-A",
                        "sample_kind": None,
                        "sample_material": None,
                        "start": pd.Timestamp(when).tz_localize(None),
                        "end": pd.NaT,
                        "collection_kind": None,
                        "equipment": None,
                        f"val_{lab.numbers}": 4.2,
                        "quality_code": None,
                        "notes": None,
                    }
                ]
            )
            at.run()
            at.file_uploader(key=f"lab_img_upload_{lab.pictures}").upload("a.png", _png(90), "image/png")
            at.run()
            next(b for b in at.button if b.label == "Submit Experiment").click().run()
    return at


def test_what_the_page_sends_is_recorded_whole_and_only_once(lab):
    name = f"page-{lab.tag}"
    when = datetime.fromisoformat(lab.time())

    first = _fill_and_submit_the_page(lab, name, when)

    assert not first.exception
    assert not first.error, [e.value for e in first.error]
    experiment = lab.rows("SELECT LabExperiment_ID FROM dbo.LabExperiment WHERE Name = ?", name)
    assert len(experiment) == 1
    exp = experiment[0][0]
    assert len(lab.experiment_samples(exp)) == 1, "the number and the picture of a bottle share its sample"
    assert lab.rows(
        "SELECT AnalysisSeries_ID, Laboratory_ID FROM dbo.LabAnalysis WHERE LabExperiment_ID = ? ORDER BY AnalysisSeries_ID",
        exp,
    ) == sorted([(lab.numbers, lab.laboratory), (lab.pictures, lab.laboratory)])
    assert len(lab.files()) == 1
    before = {t: lab.count(t) for t in ("LabExperiment", "Sample", "LabAnalysis", "Observation", "ValueImage")}

    again = _fill_and_submit_the_page(lab, name, when)

    assert any("already" in e.value for e in again.error), [e.value for e in again.error]
    assert {t: lab.count(t) for t in before} == before
    assert len(lab.files()) == 1
