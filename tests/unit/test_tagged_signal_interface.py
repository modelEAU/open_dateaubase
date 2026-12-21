"""A tagged source's declared signal interface carries many tags, one Channel each.

The interface is required: a tag is never its own interface."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from api.v1.services import ingestion_service
from api.v1.schemas.ingestion import (
    MatrixSensorIngestRequest,
    SensorChannelResolveRequest,
    SensorIngestRequest,
    VectorSensorIngestRequest,
)


@pytest.fixture
def repo(monkeypatch):
    r = MagicMock()
    r.find_channel_kind_by_name.return_value = 1
    r.find_parameter_by_name.return_value = 7
    r.find_unit_by_name.return_value = 3
    r.find_or_create_das.return_value = (10, False)
    r.find_signal_interface_by_das_and_name.return_value = None
    r.find_or_create_signal_interface.return_value = (20, False)
    monkeypatch.setattr(ingestion_service, "signal_interface_repository", r)
    return r


def _resolve(tag, **kw):
    return ingestion_service._resolve_tag_inputs(
        MagicMock(),
        das_name="das",
        tag=tag,
        channel_kind="value",
        parameter_name="pH",
        unit_name="pH",
        **kw,
    )


def test_declared_interface_is_shared_by_every_tag(repo):
    for tag in ("HMI_pH", "HMI_DO"):
        _, tag_name, *_ = _resolve(tag, signal_interface_name="plc")
        assert tag_name == tag
    names = [c.args[2] for c in repo.find_or_create_signal_interface.call_args_list]
    assert names == ["plc", "plc"]


@pytest.mark.parametrize(
    "model, extra",
    [
        (
            SensorIngestRequest,
            {"values": [{"timestamp": "2024-01-01T00:00:00Z", "value": 1.0}]},
        ),
        (SensorChannelResolveRequest, {}),
        (
            VectorSensorIngestRequest,
            {
                "binning_axis_id": 1,
                "observations": [{"timestamp": "2024-01-01T00:00:00Z", "bin_values": [1.0]}],
            },
        ),
        (
            MatrixSensorIngestRequest,
            {
                "row_axis_id": 1,
                "col_axis_id": 2,
                "observations": [
                    {"timestamp": "2024-01-01T00:00:00Z", "matrix": [[1.0]]}
                ],
            },
        ),
    ],
)
def test_tagged_requests_carry_the_declared_interface(model, extra):
    req = model(
        das_name="d",
        tag="t",
        parameter_name="p",
        unit_name="u",
        signal_interface_name="plc",
        **extra,
    )
    assert req.signal_interface_name == "plc"


@pytest.mark.parametrize(
    "model, extra",
    [
        (
            SensorIngestRequest,
            {"values": [{"timestamp": "2024-01-01T00:00:00Z", "value": 1.0}]},
        ),
        (SensorChannelResolveRequest, {}),
    ],
)
def test_tagged_requests_refuse_a_missing_interface(model, extra):
    with pytest.raises(ValidationError, match="signal_interface_name"):
        model(das_name="d", tag="t", parameter_name="p", unit_name="u", **extra)
