"""Request and response models for calibration readings, curves and channel history."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .common import UtcDatetime, UtcDatetimeOut
from .events import EventIn, EventOut, EventPatch

# ---------------------------------------------------------------------------
# Readings
# ---------------------------------------------------------------------------


class ReferenceIn(BaseModel):
    """A reference value recorded together with the reading that compares against it.

    A standard bottle is given by its `lot`, certified `value` and the lot's
    `certificate_date`; a meter value is a reading of a reference instrument at
    a `sampling_point_id`. The unit is the unit of the channel being compared.
    """

    model_config = ConfigDict(extra="forbid")

    parameter_id: int
    unit_id: int
    value: float
    lot: str | None = None
    certificate_date: UtcDatetime | None = None
    sampling_point_id: int | None = None
    equipment_id: int | None = None
    laboratory_id: int | None = None

    @model_validator(mode="after")
    def is_a_bottle_or_a_meter_value(self) -> "ReferenceIn":
        if self.lot and self.sampling_point_id is not None:
            raise ValueError("give a lot (standard bottle) or a sampling_point_id (meter value), not both")
        if not self.lot and self.sampling_point_id is None:
            raise ValueError("a standard bottle needs a lot; a meter value needs a sampling_point_id")
        if self.certificate_date is not None and not self.lot:
            raise ValueError("certificate_date only applies to a standard bottle (lot)")
        return self


class CalibrationReadingIn(BaseModel):
    """One reference point of an event, for one channel."""

    model_config = ConfigDict(extra="forbid")

    channel_id: int
    reference_observation_id: int | None = None
    reference: ReferenceIn | None = None
    as_found_value: float
    as_left_value: float | None = None
    raw_signal: float | None = None
    raw_signal_unit_id: int | None = None

    @model_validator(mode="after")
    def raw_signal_and_unit_together(self) -> "CalibrationReadingIn":
        if (self.raw_signal is None) != (self.raw_signal_unit_id is None):
            raise ValueError(
                "raw_signal and raw_signal_unit_id must both be given or both be omitted"
            )
        return self

    @model_validator(mode="after")
    def one_way_to_name_the_reference(self) -> "CalibrationReadingIn":
        if self.reference is not None and self.reference_observation_id is not None:
            raise ValueError("give reference_observation_id or reference, not both")
        return self


class CalibrationReadingOut(BaseModel):
    calibration_reading_id: int
    event_id: int
    channel_id: int
    reference_observation_id: int | None = None
    as_found_value: float
    as_left_value: float | None = None
    raw_signal: float | None = None
    raw_signal_unit_id: int | None = None


# ---------------------------------------------------------------------------
# Curves
# ---------------------------------------------------------------------------


class CalibrationCoefficient(BaseModel):
    """One polynomial term: `value` multiplies the input raised to `power`."""

    model_config = ConfigDict(extra="forbid")

    power: int = Field(ge=0)
    value: float


class CalibrationCurveIn(BaseModel):
    """The curve an instrument reports it applied to a channel."""

    model_config = ConfigDict(extra="forbid")

    channel_id: int
    input_unit_id: int
    input_min: float | None = None
    input_max: float | None = None
    coefficients: list[CalibrationCoefficient] = Field(min_length=1)

    @model_validator(mode="after")
    def coefficients_and_span_are_consistent(self) -> "CalibrationCurveIn":
        powers = [c.power for c in self.coefficients]
        duplicated = sorted({p for p in powers if powers.count(p) > 1})
        if duplicated:
            raise ValueError(f"coefficient powers must be unique; repeated: {duplicated}")
        if (
            self.input_min is not None
            and self.input_max is not None
            and not self.input_min < self.input_max
        ):
            raise ValueError("input_min must be less than input_max")
        return self


class CalibrationCurveOut(BaseModel):
    calibration_curve_id: int
    event_id: int
    channel_id: int
    input_unit_id: int
    input_unit_name: str | None = None
    input_min: float | None = None
    input_max: float | None = None
    coefficients: list[CalibrationCoefficient]


# ---------------------------------------------------------------------------
# Channel calibration history
# ---------------------------------------------------------------------------


class ResolvedReference(BaseModel):
    """A lab reference observation with the context needed to interpret it."""

    observation_id: int
    value: float | None = None
    unit_id: int | None = None
    unit_name: str | None = None
    sample_id: int | None = None
    sample_kind_name: str | None = None
    sample_identifier: str | None = None
    sample_datetime: UtcDatetimeOut | None = None
    collection_kind_name: str | None = None
    procedure_id: int | None = None
    procedure_name: str | None = None
    analysis_equipment_id: int | None = None
    analysis_datetime: UtcDatetimeOut | None = None


class HistoryReading(BaseModel):
    calibration_reading_id: int
    as_found_value: float
    as_left_value: float | None = None
    raw_signal: float | None = None
    raw_signal_unit_id: int | None = None
    raw_signal_unit_name: str | None = None
    reference: ResolvedReference | None = None


class HistoryEvent(BaseModel):
    event_id: int
    event_kind_id: int
    event_kind_name: str
    start_datetime: UtcDatetimeOut
    end_datetime: UtcDatetimeOut | None = None
    performed_by_person_id: int | None = None
    performed_by_name: str | None = None
    notes: str | None = None
    readings: list[HistoryReading]
    curve: CalibrationCurveOut | None = None


class CalibrationHistoryOut(BaseModel):
    channel_id: int
    unit_id: int | None = None
    unit_name: str | None = None
    events: list[HistoryEvent]


# ---------------------------------------------------------------------------
# Atomic event record
# ---------------------------------------------------------------------------


class EventRecordIn(BaseModel):
    """A new event with its readings, references and curves, saved together."""

    event: EventIn
    readings: list[CalibrationReadingIn] = []
    curves: list[CalibrationCurveIn] = []


class EventRecordPatch(BaseModel):
    """Replace an event's readings and curves, and optionally change the event itself."""

    event: EventPatch | None = None
    readings: list[CalibrationReadingIn]
    curves: list[CalibrationCurveIn]


class EventRecordOut(BaseModel):
    event: EventOut
    readings: list[CalibrationReadingOut]
    curves: list[CalibrationCurveOut]
