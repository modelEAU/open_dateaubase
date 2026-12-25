"""Sensors in use with their last calibration, read from a real database.

Every test builds its own site, so the list narrowed to that site holds only
what the test created.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest

pyodbc = pytest.importorskip("pyodbc")

from api.v1.repositories import calibration_repository  # noqa: E402
from api.v1.repositories import event_repository  # noqa: E402

CALIBRATION, CLEANING, VALIDATION = 1, 2, 7
ONLINE_SENSOR, OFFLINE_ANALYZER = 1, 2
NOW = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)


def _day(offset: int) -> datetime:
    """A moment ``offset`` days before NOW."""
    return NOW - timedelta(days=offset)


class Plant:
    """One site with a sampling point, a signal interface and the things placed on them."""

    def __init__(self, db) -> None:
        self.db = db
        self.cur = db.cursor()
        self.tag = uuid.uuid4().hex[:6]
        self.site = self._one("INSERT INTO dbo.Site (Name) OUTPUT INSERTED.Site_ID VALUES (?)", f"site-{self.tag}")
        self.point = self.sampling_point("inlet")
        das = self._one(
            "INSERT INTO dbo.DataAcquisitionSystem (Name) OUTPUT INSERTED.DataAcquisitionSystem_ID VALUES (?)",
            f"das-{self.tag}",
        )
        self.interface = self._one(
            "INSERT INTO dbo.SignalInterface (DataAcquisitionSystem_ID, Name) OUTPUT INSERTED.SignalInterface_ID VALUES (?, ?)",
            das, f"si-{self.tag}",
        )
        self.models = {
            kind: self._one(
                "INSERT INTO dbo.EquipmentModel (EquipmentModel, Manufacturer, EquipmentKind_ID)"
                " OUTPUT INSERTED.EquipmentModel_ID VALUES (?, ?, ?)",
                f"model-{kind}-{self.tag}", "Maker", kind,
            )
            for kind in (ONLINE_SENSOR, OFFLINE_ANALYZER)
        }
        self.db.commit()

    def _one(self, sql: str, *params) -> int:
        return self.cur.execute(sql, *params).fetchone()[0]

    def sampling_point(self, name: str, site: int | None = None) -> int:
        return self._one(
            "INSERT INTO dbo.SamplingPoint (Site_ID, SamplingPoint) OUTPUT INSERTED.SamplingPoint_ID VALUES (?, ?)",
            site or self.site, f"{name}-{self.tag}",
        )

    def sensor(
        self,
        name: str,
        *,
        kind: int | None = ONLINE_SENSOR,
        point: int | None = None,
        installed: bool = True,
        active: bool = True,
        campaign: int | None = None,
    ) -> int:
        equipment = self._one(
            "INSERT INTO dbo.Equipment (Identifier, EquipmentModel_ID, IsActive) OUTPUT INSERTED.Equipment_ID VALUES (?, ?, ?)",
            f"{name}-{self.tag}", self.models[kind] if kind else None, active,
        )
        if installed:
            self.cur.execute(
                "INSERT INTO dbo.EquipmentLocationHistory (Equipment_ID, SamplingPoint_ID, ValidFrom, Campaign_ID)"
                " VALUES (?, ?, ?, ?)",
                equipment, point or self.point, _day(1000), campaign,
            )
        self.db.commit()
        return equipment

    def channel(self, tag: str, port: int | None = None) -> int:
        stream = self._one("INSERT INTO dbo.Stream (StreamKind_ID) OUTPUT INSERTED.Stream_ID VALUES (1)")
        self.cur.execute(
            "INSERT INTO dbo.Channel (Stream_ID, SignalInterface_ID, TagName, Parameter_ID, Unit_ID) VALUES (?, ?, ?, 11, 1)",
            stream, self.interface, f"{tag}-{self.tag}",
        )
        if port is not None:
            self.cur.execute(
                "INSERT INTO dbo.ChannelPortHistory (Channel_ID, SignalInterfacePort_ID, ValidFrom) VALUES (?, ?, ?)",
                stream, port, _day(1000),
            )
        self.db.commit()
        return stream

    def port(self, name: str) -> int:
        port = self._one(
            "INSERT INTO dbo.SignalInterfacePort (SignalInterface_ID, PortIdentifier) OUTPUT INSERTED.SignalInterfacePort_ID VALUES (?, ?)",
            self.interface, name,
        )
        self.db.commit()
        return port

    def wire(self, equipment: int, start: datetime, end: datetime | None = None, port: int | None = None) -> None:
        self.cur.execute(
            "INSERT INTO dbo.EquipmentWiringHistory (Equipment_ID, SignalInterface_ID, SignalInterfacePort_ID, ValidFrom, ValidTo)"
            " VALUES (?, ?, ?, ?, ?)",
            equipment, self.interface, port, start, end,
        )
        self.db.commit()

    def person(self, first: str, last: str) -> int:
        person = self._one(
            "INSERT INTO dbo.Person (FirstName, LastName) OUTPUT INSERTED.Person_ID VALUES (?, ?)", first, last
        )
        self.db.commit()
        return person

    def calibrate(
        self, *, equipment: int | None = None, channel: int | None = None, when: datetime,
        kind: int = CALIBRATION, by: int | None = None,
    ) -> int:
        event = event_repository.insert_event(
            self.db,
            {
                "event_kind_id": kind, "start_datetime": when, "equipment_id": equipment,
                "channel_id": channel, "performed_by_person_id": by,
            },
        )
        self.db.commit()
        return event["event_id"]

    def result(self, **narrow) -> dict:
        return calibration_repository.list_sensors_by_last_calibration(
            self.db, now=NOW, **({"site_id": self.site} | narrow)
        )

    def listed(self, **narrow) -> list[dict]:
        return self.result(**narrow)["sensors"]

    def by_name(self, **narrow) -> dict[str, dict]:
        suffix = f"-{self.tag}"
        return {r["identifier"].removesuffix(suffix): r for r in self.listed(**narrow)}


@pytest.fixture
def plant(db) -> Plant:
    return Plant(db)


def test_a_sensor_never_calibrated_comes_first_and_carries_no_date(plant) -> None:
    old = plant.sensor("old")
    plant.sensor("never")
    recent = plant.sensor("recent")
    plant.calibrate(equipment=old, when=_day(200))
    plant.calibrate(equipment=recent, when=_day(3))

    rows = plant.listed()

    assert [r["identifier"].removesuffix(f"-{plant.tag}") for r in rows] == ["never", "old", "recent"]
    first = rows[0]
    assert (first["last_calibration_at"], first["last_calibration_event_id"], first["age_days"]) == (None, None, None)
    assert (first["performed_by_person_id"], first["performed_by_name"]) == (None, None)
    assert rows[1]["age_days"] == 200 and rows[2]["age_days"] == 3


def test_each_row_names_the_sensor_its_place_and_who_calibrated_it(plant) -> None:
    sensor = plant.sensor("probe")
    who = plant.person("Ada", "Lovelace")
    event = plant.calibrate(equipment=sensor, when=_day(10), by=who)

    row = plant.by_name()["probe"]

    assert (row["equipment_id"], row["sampling_point_name"], row["site_id"]) == (sensor, f"inlet-{plant.tag}", plant.site)
    assert row["site_name"] == f"site-{plant.tag}"
    assert row["model_name"] == f"model-1-{plant.tag}"
    assert (row["last_calibration_event_id"], row["performed_by_person_id"], row["performed_by_name"]) == (
        event, who, "Ada Lovelace",
    )


def test_a_calibration_without_a_person_reads_as_no_person(plant) -> None:
    sensor = plant.sensor("probe")
    plant.calibrate(equipment=sensor, when=_day(10))

    row = plant.by_name()["probe"]

    assert row["last_calibration_at"] is not None
    assert (row["performed_by_person_id"], row["performed_by_name"]) == (None, None)


def test_the_person_shown_is_the_one_of_the_latest_calibration(plant) -> None:
    sensor = plant.sensor("probe")
    early, late = plant.person("Early", "Bird"), plant.person("Late", "Owl")
    plant.calibrate(equipment=sensor, when=_day(90), by=early)
    plant.calibrate(equipment=sensor, when=_day(5), by=late)

    row = plant.by_name()["probe"]

    assert (row["age_days"], row["performed_by_name"]) == (5, "Late Owl")


def test_two_calibrations_at_the_same_moment_give_one_row_showing_the_later_recorded(plant) -> None:
    sensor = plant.sensor("probe")
    plant.wire(sensor, _day(500))
    first, second = plant.person("First", "One"), plant.person("Second", "Two")
    plant.calibrate(equipment=sensor, when=_day(5), by=first)
    plant.calibrate(channel=plant.channel("nh4"), when=_day(5), by=second)

    rows = plant.listed()

    assert len(rows) == 1 and rows[0]["performed_by_name"] == "Second Two"


def test_only_calibration_events_count(plant) -> None:
    sensor = plant.sensor("probe")
    plant.calibrate(equipment=sensor, when=_day(2), kind=CLEANING)
    plant.calibrate(equipment=sensor, when=_day(2), kind=VALIDATION)
    plant.calibrate(equipment=sensor, when=_day(50))

    assert plant.by_name()["probe"]["age_days"] == 50


def test_a_calibration_dated_in_the_future_does_not_count(plant) -> None:
    sensor = plant.sensor("probe")
    plant.calibrate(equipment=sensor, when=_day(50))
    plant.calibrate(equipment=sensor, when=NOW + timedelta(days=3))
    other = plant.sensor("planned")
    plant.calibrate(equipment=other, when=NOW + timedelta(days=3))

    rows = plant.by_name()

    assert rows["probe"]["age_days"] == 50
    assert rows["planned"]["last_calibration_at"] is None


def test_a_calibration_recorded_on_a_channel_counts_for_the_sensor_wired_to_it(plant) -> None:
    sensor = plant.sensor("probe")
    plant.wire(sensor, _day(500))
    channel = plant.channel("nh4")
    plant.calibrate(channel=channel, when=_day(20))

    assert plant.by_name()["probe"]["age_days"] == 20


def test_a_calibration_on_a_channel_counts_for_the_sensor_that_was_wired_then(plant) -> None:
    before, after = plant.sensor("before"), plant.sensor("after")
    plant.wire(before, _day(500), _day(100))
    plant.wire(after, _day(100))
    channel = plant.channel("nh4")
    plant.calibrate(channel=channel, when=_day(150))
    plant.calibrate(channel=channel, when=_day(30))

    rows = plant.by_name()

    assert rows["before"]["age_days"] == 150
    assert rows["after"]["age_days"] == 30


def test_a_channel_calibration_before_a_sensor_was_wired_does_not_count_for_it(plant) -> None:
    newcomer = plant.sensor("newcomer")
    plant.wire(newcomer, _day(100))
    plant.calibrate(channel=plant.channel("nh4"), when=_day(150))

    assert plant.by_name()["newcomer"]["last_calibration_at"] is None


def test_a_channel_on_its_own_port_counts_only_for_the_sensor_on_that_port(plant) -> None:
    port_a, port_b = plant.port("A"), plant.port("B")
    on_a, on_b = plant.sensor("on-a"), plant.sensor("on-b")
    plant.wire(on_a, _day(500), port=port_a)
    plant.wire(on_b, _day(500), port=port_b)
    plant.calibrate(channel=plant.channel("nh4", port=port_a), when=_day(7))

    rows = plant.by_name()

    assert rows["on-a"]["age_days"] == 7
    assert rows["on-b"]["last_calibration_at"] is None


def test_a_calibration_on_the_sensor_and_one_on_its_channel_at_the_same_moment_give_one_row(plant) -> None:
    sensor = plant.sensor("probe")
    plant.wire(sensor, _day(500))
    channel = plant.channel("nh4")
    plant.calibrate(equipment=sensor, when=_day(40))
    plant.calibrate(channel=channel, when=_day(40))

    rows = plant.listed()

    assert len(rows) == 1 and rows[0]["age_days"] == 40


def test_the_most_recent_of_the_two_ways_wins(plant) -> None:
    sensor = plant.sensor("probe")
    plant.wire(sensor, _day(500))
    plant.calibrate(equipment=sensor, when=_day(40))
    plant.calibrate(channel=plant.channel("nh4"), when=_day(12))

    assert plant.by_name()["probe"]["age_days"] == 12


def test_listing_twice_gives_the_same_rows(plant) -> None:
    sensor = plant.sensor("probe")
    plant.wire(sensor, _day(500))
    plant.calibrate(equipment=sensor, when=_day(40))
    plant.calibrate(channel=plant.channel("nh4"), when=_day(40))

    assert plant.listed() == plant.listed()


def test_only_online_sensors_in_use_are_listed(plant) -> None:
    plant.sensor("listed")
    plant.sensor("analyzer", kind=OFFLINE_ANALYZER)
    plant.sensor("no-model", kind=None)
    plant.sensor("shelved", installed=False)
    plant.sensor("retired", active=False)
    removed = plant.sensor("removed")
    plant.cur.execute(
        "UPDATE dbo.EquipmentLocationHistory SET ValidTo = ? WHERE Equipment_ID = ?", _day(10), removed
    )
    plant.db.commit()

    assert set(plant.by_name()) == {"listed"}


def test_the_place_is_where_the_sensor_is_installed_now(plant) -> None:
    other_site = plant.cur.execute(
        "INSERT INTO dbo.Site (Name) OUTPUT INSERTED.Site_ID VALUES (?)", f"elsewhere-{plant.tag}"
    ).fetchone()[0]
    far_point = plant.sampling_point("far", site=other_site)
    moved = plant.sensor("moved")
    plant.cur.execute(
        "UPDATE dbo.EquipmentLocationHistory SET ValidTo = ? WHERE Equipment_ID = ?", _day(30), moved
    )
    plant.cur.execute(
        "INSERT INTO dbo.EquipmentLocationHistory (Equipment_ID, SamplingPoint_ID, ValidFrom) VALUES (?, ?, ?)",
        moved, far_point, _day(30),
    )
    plant.db.commit()

    here = plant.listed()
    there = plant.listed(site_id=other_site)

    assert here == []
    assert [(r["identifier"], r["sampling_point_id"], r["site_id"]) for r in there] == [
        (f"moved-{plant.tag}", far_point, other_site)
    ]


def test_narrowing_to_a_site_keeps_sensors_at_any_of_its_sampling_points(plant) -> None:
    second = plant.sampling_point("outlet")
    plant.sensor("at-inlet")
    plant.sensor("at-outlet", point=second)
    elsewhere_site = plant.cur.execute(
        "INSERT INTO dbo.Site (Name) OUTPUT INSERTED.Site_ID VALUES (?)", f"other-{plant.tag}"
    ).fetchone()[0]
    plant.sensor("abroad", point=plant.sampling_point("abroad", site=elsewhere_site))

    assert set(plant.by_name()) == {"at-inlet", "at-outlet"}
    assert set(plant.by_name(site_id=elsewhere_site)) == {"abroad"}


def _campaign(plant) -> int:
    campaign = plant._one(
        "INSERT INTO dbo.Campaign (CampaignKind_ID, Name) OUTPUT INSERTED.Campaign_ID VALUES (1, ?)",
        f"camp-{uuid.uuid4().hex[:6]}",
    )
    plant.db.commit()
    return campaign


def test_narrowing_to_a_campaign_follows_its_equipment_locations_and_deployments(plant) -> None:
    campaign = _campaign(plant)
    listed = plant.sensor("listed")
    plant.cur.execute("INSERT INTO dbo.CampaignEquipment (Campaign_ID, Equipment_ID) VALUES (?, ?)", campaign, listed)
    plant.sensor("at-location", point=plant.sampling_point("sited"))
    plant.cur.execute(
        "INSERT INTO dbo.CampaignSamplingLocation (Campaign_ID, SamplingPoint_ID) "
        "SELECT ?, SamplingPoint_ID FROM dbo.SamplingPoint WHERE SamplingPoint = ?",
        campaign, f"sited-{plant.tag}",
    )
    plant.sensor("deployed", campaign=campaign)
    plant.sensor("outside")
    plant.db.commit()

    names = set(plant.by_name(campaign_id=campaign))

    assert names == {"listed", "at-location", "deployed"}


def test_narrowing_by_site_and_campaign_keeps_what_matches_both(plant) -> None:
    campaign = _campaign(plant)
    kept = plant.sensor("kept", campaign=campaign)
    plant.sensor("not-in-campaign")
    far_site = plant.cur.execute(
        "INSERT INTO dbo.Site (Name) OUTPUT INSERTED.Site_ID VALUES (?)", f"far-{plant.tag}"
    ).fetchone()[0]
    plant.sensor("far", point=plant.sampling_point("far", site=far_site), campaign=campaign)
    plant.db.commit()

    rows = plant.listed(campaign_id=campaign)

    assert [r["equipment_id"] for r in rows] == [kept]


def test_another_organization_neither_sees_nor_counts_towards_the_list(db, plant) -> None:
    mine = plant.sensor("mine")
    plant.calibrate(equipment=mine, when=_day(60))
    other_org = db.cursor().execute(
        "INSERT INTO dbo.Organization (Name) OUTPUT INSERTED.Organization_ID VALUES (?)", f"other-{plant.tag}"
    ).fetchone()[0]
    db.commit()

    db.execute("EXEC sp_set_session_context N'OrgId', ?", other_org)
    try:
        theirs = Plant(db)
        their_sensor = theirs.sensor("theirs")
        theirs.calibrate(equipment=their_sensor, when=_day(1))
        their_rows = theirs.by_name()
        seen_by_them = calibration_repository.list_sensors_by_last_calibration(db, now=NOW, site_id=plant.site)["sensors"]
    finally:
        db.execute("EXEC sp_set_session_context N'OrgId', 1")
        db.commit()

    assert set(their_rows) == {"theirs"} and their_rows["theirs"]["age_days"] == 1
    assert seen_by_them == []
    assert set(plant.by_name()) == {"mine"} and plant.by_name()["mine"]["age_days"] == 60
    assert calibration_repository.list_sensors_by_last_calibration(db, now=NOW, site_id=theirs.site)["sensors"] == []


def test_a_channel_with_no_port_and_one_sensor_on_its_interface_counts_for_that_sensor(plant) -> None:
    sensor = plant.sensor("alone")
    plant.wire(sensor, _day(500))
    plant.calibrate(channel=plant.channel("nh4"), when=_day(9))

    row = plant.by_name()["alone"]

    assert (row["age_days"], row["shared_connection_calibration"]) == (9, False)


def test_a_channel_with_no_port_and_several_sensors_on_its_interface_counts_for_none(plant) -> None:
    port_a, port_b = plant.port("A"), plant.port("B")
    on_a, on_b, bare = plant.sensor("on-a"), plant.sensor("on-b"), plant.sensor("bare")
    plant.wire(on_a, _day(500), port=port_a)
    plant.wire(on_b, _day(500), port=port_b)
    plant.wire(bare, _day(500))
    plant.calibrate(equipment=on_b, when=_day(300))
    plant.calibrate(channel=plant.channel("nh4"), when=_day(7))

    rows = plant.by_name()

    assert rows["on-a"]["last_calibration_at"] is None
    assert rows["bare"]["last_calibration_at"] is None
    assert rows["on-b"]["age_days"] == 300
    assert {n: r["shared_connection_calibration"] for n, r in rows.items()} == {
        "on-a": True, "on-b": True, "bare": True,
    }


def test_the_shared_connection_flag_clears_once_a_later_calibration_is_counted(plant) -> None:
    first, second = plant.sensor("first"), plant.sensor("second")
    plant.wire(first, _day(500))
    plant.wire(second, _day(500))
    plant.calibrate(channel=plant.channel("nh4"), when=_day(30))
    plant.calibrate(equipment=first, when=_day(10))

    rows = plant.by_name()

    assert rows["first"]["shared_connection_calibration"] is False
    assert rows["second"]["shared_connection_calibration"] is True


def test_a_calibration_at_the_moment_of_a_rewire_counts_for_the_new_sensor_only(plant) -> None:
    before, after = plant.sensor("before"), plant.sensor("after")
    plant.wire(before, _day(500), _day(100))
    plant.wire(after, _day(100))
    plant.calibrate(channel=plant.channel("nh4"), when=_day(100))

    rows = plant.by_name()

    assert rows["after"]["age_days"] == 100
    assert rows["before"]["last_calibration_at"] is None


def test_the_row_says_whether_the_calibration_was_recorded_on_the_sensor_or_a_channel(plant) -> None:
    on_channel, on_sensor = plant.sensor("on-channel"), plant.sensor("on-sensor")
    plant.wire(on_channel, _day(500))
    channel = plant.channel("nh4")
    plant.calibrate(channel=channel, when=_day(20))
    plant.calibrate(equipment=on_sensor, when=_day(20))

    rows = plant.by_name()

    assert (rows["on-channel"]["recorded_on_channel_id"], rows["on-channel"]["recorded_on_channel_tag"]) == (
        channel, f"nh4-{plant.tag}",
    )
    assert (rows["on-sensor"]["recorded_on_channel_id"], rows["on-sensor"]["recorded_on_channel_tag"]) == (None, None)


def test_equipment_installed_in_the_future_or_removed_in_the_future_is_judged_by_its_dates(plant) -> None:
    future = plant.sensor("future")
    leaving = plant.sensor("leaving")
    plant.cur.execute(
        "UPDATE dbo.EquipmentLocationHistory SET ValidFrom = ? WHERE Equipment_ID = ?", NOW + timedelta(days=30), future
    )
    plant.cur.execute(
        "UPDATE dbo.EquipmentLocationHistory SET ValidTo = ? WHERE Equipment_ID = ?", NOW + timedelta(days=30), leaving
    )
    plant.db.commit()

    assert set(plant.by_name()) == {"leaving"}


def test_equipment_with_no_model_or_no_kind_is_counted_as_left_out(plant) -> None:
    plant.sensor("listed")
    plant.sensor("no-model", kind=None)
    no_kind_model = plant._one(
        "INSERT INTO dbo.EquipmentModel (EquipmentModel, Manufacturer) OUTPUT INSERTED.EquipmentModel_ID VALUES (?, ?)",
        f"plain-{plant.tag}", "Maker",
    )
    equipment = plant._one(
        "INSERT INTO dbo.Equipment (Identifier, EquipmentModel_ID, IsActive) OUTPUT INSERTED.Equipment_ID VALUES (?, ?, 1)",
        f"no-kind-{plant.tag}", no_kind_model,
    )
    plant.cur.execute(
        "INSERT INTO dbo.EquipmentLocationHistory (Equipment_ID, SamplingPoint_ID, ValidFrom) VALUES (?, ?, ?)",
        equipment, plant.point, _day(1000),
    )
    plant.sensor("shelved", kind=None, installed=False)
    plant.sensor("retired", kind=None, active=False)
    plant.sensor("analyzer", kind=OFFLINE_ANALYZER)
    plant.db.commit()

    result = plant.result()

    assert {r["identifier"].removesuffix(f"-{plant.tag}") for r in result["sensors"]} == {"listed"}
    assert result["unclassified_count"] == 2


def test_the_left_out_count_follows_the_campaign(plant) -> None:
    campaign = _campaign(plant)
    plant.sensor("no-model", kind=None, campaign=campaign)
    plant.sensor("elsewhere", kind=None)

    assert plant.result(campaign_id=campaign)["unclassified_count"] == 1
    assert plant.result()["unclassified_count"] == 2


def test_narrowing_to_a_campaign_includes_sensors_wired_to_a_channel_it_uses(plant) -> None:
    campaign = _campaign(plant)
    wired = plant.sensor("wired")
    plant.wire(wired, _day(500))
    plant.sensor("outside")
    plant.cur.execute(
        "INSERT INTO dbo.CampaignStream (Campaign_ID, Stream_ID) VALUES (?, ?)", campaign, plant.channel("nh4")
    )
    plant.db.commit()

    assert set(plant.by_name(campaign_id=campaign)) == {"wired"}


def test_a_campaign_channel_shared_without_a_port_brings_in_none_of_its_sensors(plant) -> None:
    campaign = _campaign(plant)
    plant.wire(plant.sensor("one"), _day(500))
    plant.wire(plant.sensor("two"), _day(500))
    plant.cur.execute(
        "INSERT INTO dbo.CampaignStream (Campaign_ID, Stream_ID) VALUES (?, ?)", campaign, plant.channel("nh4")
    )
    plant.db.commit()

    assert plant.by_name(campaign_id=campaign) == {}


def test_a_campaign_channel_with_a_port_brings_in_the_sensor_on_that_port(plant) -> None:
    campaign = _campaign(plant)
    port_a, port_b = plant.port("A"), plant.port("B")
    plant.wire(plant.sensor("on-a"), _day(500), port=port_a)
    plant.wire(plant.sensor("on-b"), _day(500), port=port_b)
    plant.cur.execute(
        "INSERT INTO dbo.CampaignStream (Campaign_ID, Stream_ID) VALUES (?, ?)",
        campaign, plant.channel("nh4", port=port_a),
    )
    plant.db.commit()

    assert set(plant.by_name(campaign_id=campaign)) == {"on-a"}
