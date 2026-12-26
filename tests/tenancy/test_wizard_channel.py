"""A channel made with the field-system wizard is the one the importer loads into.

The wizard sends a channel as the API's channel form takes it; the importer
resolves its channel by signal interface, tag, parameter and data provenance.
Both must name the same row.
"""

from __future__ import annotations

import uuid

import pytest

pyodbc = pytest.importorskip("pyodbc")

from api.v1.repositories import channel_repository, ingestion_repository  # noqa: E402
from api.v1.schemas.channel import ChannelIn  # noqa: E402

TURBIDITY, NTU = 9, 2
IMPORTER_PROVENANCE_ID = 1  # the importer's default for a sensor channel


def _interface(db) -> int:
    tag = uuid.uuid4().hex[:8]
    cursor = db.cursor()
    das = cursor.execute(
        "INSERT INTO dbo.DataAcquisitionSystem (Name) OUTPUT INSERTED.DataAcquisitionSystem_ID VALUES (?)", tag
    ).fetchone()[0]
    interface = cursor.execute(
        "INSERT INTO dbo.SignalInterface (DataAcquisitionSystem_ID, Name) OUTPUT INSERTED.SignalInterface_ID VALUES (?, ?)",
        das,
        tag,
    ).fetchone()[0]
    db.commit()
    return interface


def _sensor_kind_id(db) -> int:
    """What the wizard does: find the kind named Sensor in the lookup."""
    row = db.cursor().execute(
        "SELECT DataProvenanceKind_ID FROM dbo.DataProvenanceKind WHERE Name = ?", "Sensor"
    ).fetchone()
    return row[0]


def _wizard_payload(interface: int, tag: str, provenance: int) -> dict:
    payload = {
        "signal_interface_id": interface,
        "tag_name": tag,
        "parameter_id": TURBIDITY,
        "value_kind_id": None,
        "unit_id": NTU,
        "data_provenance_kind_id": provenance,
    }
    return ChannelIn(**payload).model_dump()


def _importer_resolve(db, interface: int, tag: str) -> int:
    return ingestion_repository.find_or_create_sensor_metadata(
        db,
        signal_interface_id=interface,
        tag_name=tag,
        parameter_id=TURBIDITY,
        unit_id=NTU,
        data_provenance_id=IMPORTER_PROVENANCE_ID,
        value_kind_id=1,
    )


def test_a_channel_made_by_the_wizard_is_the_channel_the_importer_resolves(db):
    interface, tag = _interface(db), "wizard-tag"
    made = channel_repository.insert_channel(db, _wizard_payload(interface, tag, _sensor_kind_id(db)))
    db.commit()

    resolved = [_importer_resolve(db, interface, tag) for _ in range(3)]

    assert resolved == [made["channel_id"]] * 3
    assert db.cursor().execute(
        "SELECT COUNT(*) FROM dbo.Channel WHERE SignalInterface_ID = ?", interface
    ).fetchone()[0] == 1

