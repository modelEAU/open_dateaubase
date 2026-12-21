"""Entries of the shared equipment-model catalog the demo equipment refers to."""

from __future__ import annotations

from collections.abc import Sequence

from open_dateaubase.client import DateaubaseClient


def ensure_model(
    client: DateaubaseClient,
    *,
    manufacturer: str,
    equipment_model: str,
    method: str | None = None,
    equipment_kind_id: int | None = None,
    parameter_ids: Sequence[int] = (),
) -> int:
    """Return the catalog model, adding it when the catalog lacks it.

    The catalog is shared by every organization, so a model another
    organization already entered is reused as it is.
    """
    for model in client.equipment.list_models_lookup():
        if model["manufacturer"] == manufacturer and model["model_name"] == equipment_model:
            return model["model_id"]
    model_id = client.equipment.create_model(
        {
            "manufacturer": manufacturer,
            "equipment_model": equipment_model,
            "method": method,
            "equipment_kind_id": equipment_kind_id,
        }
    )["model_id"]
    for parameter_id in parameter_ids:
        client.equipment.add_model_parameter(model_id, parameter_id)
    return model_id
