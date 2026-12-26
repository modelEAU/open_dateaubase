"""Shared FK option resolution and inline vocabulary-creation helpers.

Leaf module imported by ``crud_form``, ``entity_picker``, and ``generic_crud``.
Must not import ``crud_form``, ``entity_picker``, ``form_dialog``, or ``generic_crud``.
"""

from __future__ import annotations

from collections.abc import Callable

from app import api_client as api
from app.auth import is_platform_admin
from app.components.form_specs import get_form_fields
from app.components.measurement_builder import label_key
from app.components.schema_registry import is_shared, load_table
from app.components.wording import words

LookupFn = Callable[[str], list[dict]]

#: fk_table -> (form slug, api_client create function, the form's name field).
#: Neither the form's shape nor the create signature is uniform across entities,
#: so this cannot be derived. A table absent from here is still pickable, just
#: not creatable — Person, whose name is two fields, is deliberately absent.
FORM_ENTITY: dict[str, tuple[str, str, str]] = {
    "SamplingPoint": ("sampling_location", "create_sampling_location", "name"),
    "Parameter": ("parameter", "create_parameter", "parameter"),
    "Unit": ("unit", "create_unit", "unit"),
    "Laboratory": ("laboratory", "create_laboratory", "name"),
    "SampleKind": ("sample_kind", "create_sample_kind", "name"),
    "SampleMaterialKind": ("sample_material_kind", "create_sample_material_kind", "name"),
    "SampleCollectionKind": (
        "sample_collection_kind",
        "create_sample_collection_kind",
        "name",
    ),
    "Equipment": ("equipment", "create_equipment", "identifier"),
    "Campaign": ("campaign", "create_campaign", "name"),
    "Procedures": ("procedure", "create_procedure", "procedure_name"),
    "QualityCode": ("quality_code", "create_quality_code", "name"),
    "DataAcquisitionSystem": ("das", "create_das", "name"),
    "SignalInterface": ("signal_interface", "create_signal_interface", "name"),
}

#: Entities that belong to a parent the form deliberately leaves to the page.
NEEDS_PARENT: set[str] = {"SamplingPoint", "SignalInterface"}


def may_create(fk_table: str) -> bool:
    """Whether the API lets the signed-in account add a row to this table."""
    return is_platform_admin() or not is_shared(fk_table)


def ask_platform_admin(fk_table: str) -> str:
    """What to tell an account that may not add the row it is missing."""
    return (
        f"{words(fk_table)} is shared by every organization; "
        "ask a platform admin to add a missing value."
    )


def can_create_from_name(fk_table: str) -> bool:
    """Whether a row of this table can be made from its name alone."""
    entry = FORM_ENTITY.get(fk_table)
    if entry is None or fk_table in NEEDS_PARENT:
        return False
    slug, _, name_field = entry
    return not [
        f for f in get_form_fields(slug) if f.get("required") and f["name"] != name_field
    ]


def id_of(lookup: LookupFn, fk_table: str, name: str) -> int:
    """Return one name's primary key id, read back from the lookup.

    Round-trips through ``lookup`` rather than trusting each create response's
    shape, which differs per endpoint.
    """
    key = label_key(fk_table)
    pk = load_table(fk_table).pk_field
    for row in lookup(fk_table):
        if str(row.get(key)) == name:
            return row[pk]
    raise KeyError(f"{name!r} is not in the {words(fk_table).lower()} lookup")


def create_from_name(fk_table: str, name: str, lookup: LookupFn) -> int:
    """Create one row of a name-only entity and return its id."""
    _, create_fn, name_field = FORM_ENTITY[fk_table]
    getattr(api, create_fn)({name_field: name})
    api.clear_lookup_caches()
    return id_of(lookup, fk_table, name)


def normalize_options(raw: list[dict]) -> list[dict]:
    """Coerce a lookup list to [{"id": …, "label": …, "description": …}] for select fields."""
    if not raw:
        return []
    sample = raw[0]
    id_keys = [k for k in sample if k.endswith("_id")]
    label_keys = [
        k for k in sample if k in ("name", "label", "unit", "identifier", "code", "tag")
    ]
    has_desc = "description" in sample
    if id_keys and label_keys:
        return [
            {
                "id": r[id_keys[0]],
                "label": str(r[label_keys[0]]),
                **({"description": r.get("description") or ""} if has_desc else {}),
            }
            for r in raw
        ]
    keys = list(sample.keys())
    if len(keys) >= 2:
        return [{"id": r[keys[0]], "label": str(r[keys[1]])} for r in raw]
    return [{"id": r[keys[0]], "label": str(r[keys[0]])} for r in raw]


def resolve_fk_options(form_fields: list[dict]) -> list[dict]:
    """Replace ``options_fn`` keys with live ``options`` lists from api_client."""
    resolved = []
    for field in form_fields:
        f = dict(field)
        fn_name = f.pop("options_fn", None)
        if fn_name:
            fn = getattr(api, fn_name, None)
            if fn:
                try:
                    f["options"] = normalize_options(fn())
                except (api.APIError, LookupError, TypeError, ValueError):
                    f["options"] = []
            else:
                f["options"] = []
        resolved.append(f)
    return resolved
