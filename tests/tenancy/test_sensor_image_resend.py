"""An image sent again for a channel and instant leaves the stored image and its file alone."""

from __future__ import annotations

import hashlib
import io
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from PIL import Image

pyodbc = pytest.importorskip("pyodbc")

from api.config import settings  # noqa: E402
from api.v1.services import ingestion_service  # noqa: E402

AT = datetime(2026, 3, 1, 12, 0, 0, tzinfo=timezone.utc)


def _image(colour: str, fmt: str = "PNG") -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), colour).save(buffer, format=fmt)
    return buffer.getvalue()


def _send(db, names: dict, image: bytes, at: datetime = AT) -> dict:
    return ingestion_service.ingest_sensor_image(
        db,
        das_name=names["das"],
        tag=names["tag"],
        equipment_name=None,
        signal_interface_name=names["interface"],
        channel_kind="value",
        parameter_name="Turbidity",
        unit_name="NTU",
        timestamp=at.isoformat(),
        quality_code=None,
        data_provenance_kind_id=1,
        filename=None,
        image_bytes=image,
    )


def _files(directory: Path) -> list[Path]:
    return sorted(p for p in directory.rglob("*") if p.is_file())


@pytest.fixture
def uploads(tmp_path, monkeypatch) -> Path:
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "images"))
    return tmp_path / "images"


@pytest.fixture
def names() -> dict:
    tag = uuid.uuid4().hex[:8]
    return {"das": f"das-{tag}", "interface": f"si-{tag}", "tag": f"cam-{tag}"}


@pytest.mark.parametrize("format_", ["PNG", "JPEG"], ids=["same-extension", "other-extension"])
def test_a_different_image_at_the_same_instant_keeps_the_stored_image_and_file(db, uploads, names, format_):
    first, second = _image("red"), _image("blue", format_)
    stored = _send(db, names, first)
    db.commit()
    (path,) = _files(uploads)

    again = _send(db, names, second)
    db.commit()

    assert again["value_image_id"] == -1
    assert again["storage_path"] == stored["storage_path"]
    assert again["sha256"] == hashlib.sha256(first).hexdigest()
    assert _files(uploads) == [path]
    assert path.read_bytes() == first
    held = db.cursor().execute(
        "SELECT COUNT(*) FROM dbo.ValueImage vi JOIN dbo.Observation o ON o.Observation_ID = vi.Observation_ID"
        " WHERE o.Channel_ID = ?",
        stored["channel_id"],
    ).fetchone()[0]
    assert held == 1


def test_the_same_image_sent_again_changes_nothing(db, uploads, names):
    image = _image("green")
    stored = _send(db, names, image, AT.replace(hour=13))
    db.commit()
    (path,) = _files(uploads)
    mtime = path.stat().st_mtime_ns

    for _ in range(3):
        again = _send(db, names, image, AT.replace(hour=13))
        db.commit()
        assert again["storage_path"] == stored["storage_path"]

    assert _files(uploads) == [path]
    assert path.stat().st_mtime_ns == mtime
