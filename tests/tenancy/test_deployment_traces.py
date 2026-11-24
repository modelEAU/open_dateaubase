"""The deployment-trace lookup against a real database: each row names its stream.

One channel outlives the equipment wired to it, so every deployment period of
a channel must carry the channel's own tag, and an unplaced channel too.
"""

from __future__ import annotations

import uuid
from datetime import datetime

import pytest

pyodbc = pytest.importorskip("pyodbc")

from api.v1.repositories import ingestion_repository, temporal_history_repository  # noqa: E402
from tests.tenancy.test_calibration_records import db  # noqa: E402,F401  (scratch database fixture)

TURBIDITY, NTU, CAMPAIGN_KIND = 9, 1, 1


def _one(cur, sql: str, *params) -> int:
    return cur.execute(sql, *params).fetchone()[0]


def _channel(cur, signal_interface, tag: str) -> int:
    stream = ingestion_repository._insert_stream(cur, ingestion_repository._STREAM_KIND_SENSOR)
    cur.execute(
        "INSERT INTO dbo.Channel (Stream_ID, SignalInterface_ID, TagName, Parameter_ID, Unit_ID)"
        " VALUES (?, ?, ?, ?, ?)",
        stream, signal_interface, tag, TURBIDITY, NTU,
    )
    return stream


def _interface(cur, tag: str) -> int:
    das = _one(cur, "INSERT INTO dbo.DataAcquisitionSystem (Name) OUTPUT INSERTED.DataAcquisitionSystem_ID VALUES (?)", f"das-{tag}")
    return _one(
        cur,
        "INSERT INTO dbo.SignalInterface (DataAcquisitionSystem_ID, Name) OUTPUT INSERTED.SignalInterface_ID VALUES (?, ?)",
        das, f"si-{tag}",
    )


def test_every_deployment_period_of_a_channel_carries_the_channels_tag(db) -> None:  # noqa: F811
    cur = db.cursor()
    tag = f"Turb/{uuid.uuid4().hex[:6]}"
    interface = _interface(cur, tag)
    channel = _channel(cur, interface, tag)
    point = _one(
        cur,
        "INSERT INTO dbo.SamplingPoint (Site_ID, SamplingPoint) OUTPUT INSERTED.SamplingPoint_ID"
        " SELECT TOP 1 Site_ID, ? FROM dbo.Site",
        f"sp-{tag}",
    )
    campaign = _one(
        cur,
        "INSERT INTO dbo.Campaign (CampaignKind_ID, Name, CampaignStartDateTime)"
        " OUTPUT INSERTED.Campaign_ID VALUES (?, ?, ?)",
        CAMPAIGN_KIND, f"c-{tag}", datetime(2026, 1, 1),
    )
    model = _one(cur, "INSERT INTO dbo.EquipmentModel (EquipmentModel, Manufacturer) OUTPUT INSERTED.EquipmentModel_ID VALUES (?, ?)", f"m-{tag}", "Acme")
    swap = datetime(2026, 7, 1)
    for number, (start, end) in enumerate([(datetime(2026, 1, 1), swap), (swap, None)], start=1):
        equipment = _one(
            cur,
            "INSERT INTO dbo.Equipment (EquipmentModel_ID, Identifier) OUTPUT INSERTED.Equipment_ID VALUES (?, ?)",
            model, f"eq{number}-{tag}",
        )
        cur.execute(
            "INSERT INTO dbo.EquipmentWiringHistory (Equipment_ID, SignalInterface_ID, ValidFrom, ValidTo) VALUES (?, ?, ?, ?)",
            equipment, interface, start, end,
        )
        cur.execute(
            "INSERT INTO dbo.EquipmentLocationHistory (Equipment_ID, SamplingPoint_ID, ValidFrom, ValidTo, Campaign_ID)"
            " VALUES (?, ?, ?, ?, ?)",
            equipment, point, start, end, campaign,
        )
    unplaced_tag = f"Loose/{uuid.uuid4().hex[:6]}"
    unplaced = _channel(cur, _interface(cur, unplaced_tag), unplaced_tag)
    db.commit()

    traces = temporal_history_repository.list_deployment_traces(db)

    mine = [t for t in traces if t["channel_id"] == channel]
    assert len(mine) == 2  # two deployment periods, two pieces of equipment
    assert {t["tag_name"] for t in mine} == {tag}
    assert len({t["equipment_identifier"] for t in mine}) == 2
    loose = [t for t in traces if t["channel_id"] == unplaced]
    assert [t["tag_name"] for t in loose] == [unplaced_tag]
