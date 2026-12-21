"""A channel is on a signal interface or produced by a step; a produced channel has no tag.

A step's output is identified by (step, parameter, kind), a step consumes a
stream once, and the writers repeat without creating a second row.
"""

from __future__ import annotations

import itertools
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from tests.tenancy.channel_sql import BASE, VALUE_AND_STATUS, channel, edge
from tests.tenancy.test_migration import _counts, _run, _schema, scratch_db  # noqa: F401
from tests.tenancy.test_migration_v28 import FORWARD, ROLLBACK, V270, V280, _build

pyodbc = pytest.importorskip("pyodbc")

from api.dialect import IntegrityViolation  # noqa: E402
from api.v1.repositories import channel_repository, ingestion_repository  # noqa: E402
from open_dateaubase.lineage import get_lineage_backward  # noqa: E402
from open_dateaubase.meteaudata_bridge import ProcessingRunConflict, record_processing  # noqa: E402

TURBIDITY, AMMONIUM, NTU, MG_PER_L, SENSOR = 9, 11, 2, 1, 1
_RUNS = itertools.count()


class Bench:
    """Helpers that add rows on the shared scratch database under unique names."""

    def __init__(self, db):
        self.db = db
        self.cur = db.cursor()

    def interface(self) -> int:
        tag = uuid.uuid4().hex[:8]
        das = self.cur.execute(
            "INSERT INTO dbo.DataAcquisitionSystem (Name) OUTPUT INSERTED.DataAcquisitionSystem_ID VALUES (?)", tag
        ).fetchone()[0]
        si = self.cur.execute(
            "INSERT INTO dbo.SignalInterface (DataAcquisitionSystem_ID, Name) OUTPUT INSERTED.SignalInterface_ID VALUES (?, ?)",
            das,
            tag,
        ).fetchone()[0]
        self.db.commit()
        return si

    def raw(self, tag: str, *, interface: int | None = None, parameter: int = TURBIDITY) -> int:
        return ingestion_repository.find_or_create_sensor_metadata(
            self.db,
            signal_interface_id=interface or self.interface(),
            tag_name=tag,
            parameter_id=parameter,
            unit_id=NTU if parameter == TURBIDITY else MG_PER_L,
            data_provenance_id=SENSOR,
        )

    def step(self, name: str | None = None) -> int:
        step = self.cur.execute(
            "INSERT INTO dbo.ProcessingStep (Name, ExecutedDateTime) OUTPUT INSERTED.ProcessingStep_ID VALUES (?, ?)",
            name or f"step-{uuid.uuid4().hex[:8]}",
            datetime(2026, 1, 1) + timedelta(seconds=next(_RUNS)),
        ).fetchone()[0]
        self.db.commit()
        return step

    def derived(self, source: int, step: int) -> int:
        return ingestion_repository.find_or_create_derived_metadata(
            self.db, source_channel_id=source, produced_by_step_id=step
        )

    def one(self, sql: str, *params):
        return self.cur.execute(sql, *params).fetchone()[0]

    def insert_channel(self, *, tag, interface=None, step=None, parameter=TURBIDITY, kind=1):
        stream = ingestion_repository._insert_stream(self.cur, ingestion_repository._STREAM_KIND_SENSOR)
        self.cur.execute(
            "INSERT INTO dbo.Channel (Stream_ID, SignalInterface_ID, TagName, Parameter_ID, ChannelKind_ID, ProducedByStep_ID, Unit_ID)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            stream, interface, tag, parameter, kind, step, NTU if parameter == TURBIDITY else MG_PER_L,
        )
        return stream


@pytest.fixture
def bench(db):  # noqa: F811
    yield Bench(db)
    db.rollback()


def _rejected(bench, constraint, **channel_args):
    with pytest.raises(IntegrityViolation, match=constraint):
        bench.insert_channel(**channel_args)
    bench.db.rollback()


def test_a_channel_has_an_interface_or_a_step(bench):
    _rejected(bench, "CK_Channel_HasOrigin", tag="orphan")


def test_a_raw_channel_needs_a_tag(bench):
    _rejected(bench, "CK_Channel_TagIffNotDerived", tag=None, interface=bench.interface())


def test_a_produced_channel_has_no_tag(bench):
    _rejected(bench, "CK_Channel_TagIffNotDerived", tag="named", step=bench.step())


def test_a_step_produces_one_channel_per_parameter_and_kind(bench):
    step = bench.step()
    bench.insert_channel(tag=None, step=step)
    bench.insert_channel(tag=None, step=step, parameter=AMMONIUM)  # another parameter
    bench.insert_channel(tag=None, step=step, kind=2)  # another kind
    bench.db.commit()
    _rejected(bench, "UQ_Channel_StepOutput", tag=None, step=step)


def test_a_step_consumes_a_stream_once(bench):
    step, source = bench.step(), bench.raw(f"in-{uuid.uuid4().hex[:6]}")
    insert = "INSERT INTO dbo.ProcessingLineage (ProcessingStep_ID, Stream_ID) VALUES (?, ?)"
    bench.cur.execute(insert, step, source)
    with pytest.raises(IntegrityViolation, match="UQ_ProcessingLineage_StepStream"):
        bench.cur.execute(insert, step, source)


def test_the_derived_writer_repeats_without_a_second_channel_or_edge(bench):
    source, step = bench.raw(f"in-{uuid.uuid4().hex[:6]}"), bench.step()

    ids = {bench.derived(source, step) for _ in range(3)}

    assert len(ids) == 1
    out = bench.one("SELECT COUNT(*) FROM dbo.Channel WHERE ProducedByStep_ID = ?", step)
    assert out == 1
    assert bench.one("SELECT COUNT(*) FROM dbo.ProcessingLineage WHERE ProcessingStep_ID = ?", step) == 1
    row = bench.cur.execute(
        "SELECT TagName, SignalInterface_ID, DataProvenanceKind_ID FROM dbo.Channel WHERE Stream_ID = ?", ids.pop()
    ).fetchone()
    assert tuple(row) == (None, None, 7)


def test_sources_sharing_a_tag_get_their_own_output_per_step(bench):
    tag = f"same-{uuid.uuid4().hex[:6]}"
    a, b = bench.raw(tag), bench.raw(tag)  # one tag on two interfaces
    assert a != b

    out_a, out_b = bench.derived(a, bench.step()), bench.derived(b, bench.step())

    assert out_a != out_b


def test_two_sources_of_one_step_feed_its_one_output(bench):
    a, b = bench.raw(f"a-{uuid.uuid4().hex[:6]}"), bench.raw(f"b-{uuid.uuid4().hex[:6]}")
    step = bench.step()

    out = bench.derived(a, step)

    assert bench.derived(b, step) == out
    assert bench.one("SELECT COUNT(*) FROM dbo.ProcessingLineage WHERE ProcessingStep_ID = ?", step) == 2


def test_a_derived_channel_is_named_from_its_parameter_and_step(bench):
    source = bench.raw(f"in-{uuid.uuid4().hex[:6]}")
    step = bench.step("Outlier removal")

    derived = channel_repository.get_channel_by_id(bench.db, bench.derived(source, step))
    raw = channel_repository.get_channel_by_id(bench.db, source)

    assert derived["tag_name"] is None
    assert derived["display_name"] == "Turbidity (Outlier removal)"
    assert raw["display_name"] == raw["tag_name"]


def _record(bench, sources, params, executed_at=datetime(2026, 5, 1, tzinfo=timezone.utc)):
    step_id = record_processing(
        source_stream_ids=sources,
        method_name="smooth",
        method_version=None,
        operation_kind_id=2,
        method_parameters=params,
        executed_at=executed_at,
        executed_by_person_id=None,
        conn=bench.db,
    )
    bench.db.commit()
    return step_id


def test_a_run_is_one_step_whatever_its_inputs(bench):
    a, b = bench.raw(f"a-{uuid.uuid4().hex[:6]}"), bench.raw(f"b-{uuid.uuid4().hex[:6]}")
    params = {"run": uuid.uuid4().hex}

    first = _record(bench, [a], params)

    assert _record(bench, [a], params) == first  # repeated
    assert _record(bench, [a, a], params) == first  # an input listed twice is still one input
    with pytest.raises(ProcessingRunConflict):
        _record(bench, [b], params)  # the same run cannot have consumed other inputs
    bench.db.rollback()
    later = datetime(2026, 5, 2, tzinfo=timezone.utc)
    assert _record(bench, [b], params, executed_at=later) != first  # another run of the method
    assert bench.one("SELECT COUNT(*) FROM dbo.ProcessingLineage WHERE ProcessingStep_ID = ?", first) == 1


def test_method_parameters_are_stored_on_the_step_as_json(bench):
    run = uuid.uuid4().hex
    step = _record(bench, [bench.raw(f"p-{run[:6]}")], {"window": 3, "run": run})

    stored = bench.one("SELECT MethodParameters FROM dbo.ProcessingStep WHERE ProcessingStep_ID = ?", step)

    assert stored == f'{{"run": "{run}", "window": 3}}'


def test_backward_lineage_lists_every_input_of_the_producing_step(bench):
    a, b = bench.raw(f"a-{uuid.uuid4().hex[:6]}"), bench.raw(f"b-{uuid.uuid4().hex[:6]}")
    step = _record(bench, [b, a], {"run": uuid.uuid4().hex})
    out = bench.derived(a, step)

    (produced,) = get_lineage_backward(out, bench.db)

    assert produced["processing_step"]["ProcessingStep_ID"] == step
    assert produced["input_channel_ids"] == sorted([a, b])


# --- upgrading and rolling back a database that has derived channels ---------

LEGACY = (
    BASE
    + VALUE_AND_STATUS
    + channel("d1", step="S1", legacy=True)
    + edge("S1", "v1")
    + channel("d2", step="S2", legacy=True)
    + edge("S2", "v2")
)


def _derived_tags(db):
    return sorted(
        r[0] for r in db.execute("SELECT TagName FROM dbo.Channel WHERE ProducedByStep_ID IS NOT NULL").fetchall() if r[0]
    )


def test_migration_clears_derived_tags_and_rollback_composes_new_ones(scratch_db):  # noqa: F811
    old = _build(scratch_db, V270)
    _run(old, LEGACY)
    before_schema = _schema(old)

    _run(old, FORWARD)

    assert _derived_tags(old) == []
    assert _schema(old) == _schema(_build(scratch_db, V280))

    _run(old, ROLLBACK)

    assert _schema(old) == before_schema
    assert _derived_tags(old) == ["S1", "S2"]  # no parameter: the step name


MIGRATION_REFUSALS = {
    "channel_with_no_origin": (channel("x"), "neither on a signal interface"),
    "step_with_two_outputs_of_one_kind": (
        channel("a", step="S1", legacy=True) + channel("b", step="S1", legacy=True),
        "same parameter and channel kind",
    ),
    "input_recorded_twice": (edge("S1", "v1") + edge("S1", "v1"), "more than once"),
}


@pytest.mark.parametrize("rows, message", MIGRATION_REFUSALS.values(), ids=MIGRATION_REFUSALS.keys())
def test_migration_refuses_what_the_new_constraints_forbid_and_changes_nothing(scratch_db, rows, message):  # noqa: F811
    old = _build(scratch_db, V270)
    _run(old, BASE + VALUE_AND_STATUS + rows)
    before_schema, before_counts = _schema(old), _counts(old, 1)

    with pytest.raises(pyodbc.Error, match=message):
        _run(old, FORWARD)
    old.execute("SET NOEXEC OFF")

    assert old.execute("SELECT MAX(Version) FROM dbo.SchemaVersion").fetchone()[0] == "2.7.0"
    assert old.execute("SELECT is_enabled FROM sys.security_policies").fetchone()[0]
    assert _schema(old) == before_schema
    assert _counts(old, 1) == before_counts


def test_rollback_refuses_when_one_step_made_channels_of_two_kinds(scratch_db):  # noqa: F811
    new = _build(scratch_db, V280)
    _run(new, BASE + VALUE_AND_STATUS + channel("", step="S1", kind=1) + channel("", step="S1", kind=2))
    before_schema, before_counts = _schema(new), _counts(new, 1)

    with pytest.raises(pyodbc.Error, match="different channel kinds"):
        _run(new, ROLLBACK)
    new.execute("SET NOEXEC OFF")

    assert new.execute("SELECT MAX(Version) FROM dbo.SchemaVersion").fetchone()[0] == "2.8.0"
    assert _schema(new) == before_schema
    assert _counts(new, 1) == before_counts
