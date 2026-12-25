"""Reusable ingest blocks (scalar / vector / matrix / image).

Behavior-preserving extraction of the four tabs in `app/pages/sensor_ingest.py`.
Each block is parameterized by:

- `key_prefix`: namespace for all session_state and widget keys
- `lookups`: dict pre-loaded by the caller (avoids re-loading lookups per tab)
- `submit_fn`: callable invoked when the user clicks "Submit to Database"
- `context`: "sensor" or "lab" — reserved for lab-specific tweaks (Wave F3)

For scalar/vector/matrix, `submit_fn(mode, payload)` where ``mode`` is
``"tagless"`` or ``"tagged"`` and ``payload`` is the API request body. The fn
must return the parsed response dict containing ``rows_written`` and
``channel_id``.

For the image block, `submit_fn(**kwargs)` is called with the same keyword
arguments the sensor `ingest_sensor_image` API client exposes.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any, Literal

import pandas as pd
import streamlit as st

from app.api_client import APIError, list_model_parameters
from app.components.ingest_common import (
    MATRIX_PREVIEW_MAX_OBS,
    MODE_TAGGED,
    SCALAR_PREVIEW_MAX_ROWS,
    VECTOR_PREVIEW_MAX_OBS,
    build_matrix_observations_payload,
    build_matrix_preview_df,
    build_scalar_preview_df,
    build_scalar_values_payload,
    build_sensor_ingest_payload,
    build_vector_observations_payload,
    build_vector_preview_df,
    ensure_state,
    format_utc_preview,
    missing_hint as _missing_hint,
    parse_matrix_csv,
    parse_scalar_csv,
    parse_vector_csv,
    render_axis_select,
    render_channel_identity_header,
    render_csv_input_block,
    sensor_provenance_name,
)
from app.components.kind_select import select_or_none
from app.components.param_unit import units_for_parameter
from app.components.problems import explain
from app.components.schema_registry import describe
from app.components.timezone_select import local_now, timezone_selector

Context = Literal["sensor", "lab"]


def _params_for_model(model_id: int | None, all_params: list[dict]) -> tuple[list[dict], str | None]:
    """Parameters configured for an equipment model, else all (with a note).

    Cached per model_id in session_state. A model with no configured parameters
    falls back to the full list rather than blocking the user.
    """
    if model_id is None:
        return all_params, None
    cache = f"_ingest_model_params_{model_id}"
    if cache not in st.session_state:
        try:
            st.session_state[cache] = list_model_parameters(model_id)
        except APIError:
            st.session_state[cache] = []
    got = st.session_state[cache]
    if got:
        return got, None
    return all_params, "No parameters configured for this equipment model — showing all."


def _parameter_unit_selects(
    key_prefix: str,
    parameters_lookup: list[dict],
    units_lookup: list[dict],
    model_id: int | None,
) -> tuple[str | None, str | None]:
    """Render the cascading Parameter + Unit selects.

    Parameters are scoped to the equipment model (when known);
    units are scoped to the chosen parameter. Returns (parameter_name, unit_name).
    Stale selections that fall outside the narrowed option set are dropped by
    ``select_or_none``, so the selectbox never errors on a value not in ``options``.
    """
    params, param_note = _params_for_model(model_id, parameters_lookup)
    param_id_by_label = {p["parameter_name"]: p["parameter_id"] for p in params}
    param_labels = list(param_id_by_label)

    col2, col3 = st.columns(2)
    with col2:
        pkey = f"{key_prefix}_parameter"
        parameter_name = select_or_none(
            "Parameter",
            param_labels,
            key=pkey,
            help="Measured analyte or parameter (e.g. TSS, pH)",
        )
        if param_note:
            st.caption(param_note)

    parameter_id = param_id_by_label.get(parameter_name)
    units, unit_note = units_for_parameter(parameter_id, units_lookup)
    unit_labels = [u["unit"] for u in units]
    with col3:
        ukey = f"{key_prefix}_unit"
        unit_name = select_or_none(
            "Unit",
            unit_labels,
            key=ukey,
            help="Unit of measurement for values stored in this channel (e.g. mg/L, NTU)",
        )
        if unit_note:
            st.caption(unit_note)

    return parameter_name, unit_name


def _required_fields_for_identity(
    identity: dict[str, Any],
    parameter_name: str | None,
    unit_name: str | None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if identity["mode_key"] == "tagless":
        req: dict[str, Any] = {
            "DAS": identity["das_name"],
            "Equipment": identity["equipment_name"],
            "Signal interface": identity["signal_interface_name"],
            "Parameter": parameter_name,
            "Unit": unit_name,
        }
    else:
        req = {
            "DAS name": identity["das_name"],
            "Tag": identity["tag"],
            "Signal interface": identity["signal_interface_name"],
            "Parameter": parameter_name,
            "Unit": unit_name,
        }
    if extra:
        req.update(extra)
    return req


def _submit_tabular_block(
    *,
    key_prefix: str,
    lookups: dict,
    identity: dict[str, Any],
    parameter_name: str | None,
    unit_name: str | None,
    valid_items: list[dict],
    required: dict[str, Any],
    parsed_key: str,
    errors_key: str,
    last_raw_key: str,
    items_key: str,
    build_items_fn: Callable[[list[dict]], list[dict]],
    submit_fn: Callable[[str, dict], dict],
    extra_fields: dict[str, Any] | None = None,
    success_prefix: str = "",
) -> None:
    has_required = all(required.values())
    submit_disabled = len(valid_items) == 0 or not has_required
    if not has_required and len(valid_items) > 0:
        st.info(_missing_hint(required))

    if st.button(
        "Submit to Database",
        disabled=submit_disabled,
        type="primary",
        key=f"{key_prefix}_submit_btn",
    ):
        payload = build_sensor_ingest_payload(
            mode_key=identity["mode_key"],
            identity=identity,
            parameter_name=parameter_name,
            unit_name=unit_name,
            data_provenance_kind_id=1,
            strict=bool(lookups.get("das")),
            items_key=items_key,
            items=build_items_fn(valid_items),
            extra_fields=extra_fields,
        )
        try:
            with st.spinner("Submitting..."):
                result = submit_fn(identity["mode_key"], payload)
            st.success(
                f"{success_prefix}Ingested {result['rows_written']} rows into channel **{result['channel_id']}**"
            )
            st.session_state[parsed_key] = []
            st.session_state[errors_key] = []
            st.session_state[last_raw_key] = ""
        except APIError as e:
            st.error(explain(e, action="recorded"))


# ---------------------------------------------------------------------------
# Scalar
# ---------------------------------------------------------------------------


def scalar_ingest_block(
    *,
    key_prefix: str,
    lookups: dict,
    submit_fn: Callable[[str, dict], dict],
    context: Context = "sensor",
) -> None:
    """Render the scalar ingest UI and submit via ``submit_fn(mode, payload)``."""
    del context
    ensure_state(key_prefix, "parsed_rows", "parse_errors")

    parameters_lookup = lookups["parameters"]
    units_lookup = lookups["units"]
    provenance_name = sensor_provenance_name(lookups)

    with st.container(border=True):
        st.subheader("Channel Identity")
        identity = render_channel_identity_header(
            key_prefix=key_prefix,
            lookups=lookups,
            tag_placeholder="e.g. PLC1.pH_sensor",
        )
        parameter_name, unit_name = _parameter_unit_selects(
            key_prefix, parameters_lookup, units_lookup, identity["model_id"]
        )
        st.markdown(f"**Data Provenance:** {provenance_name}")

    raw_csv = render_csv_input_block(
        key_prefix=key_prefix,
        placeholder="""timestamp,value,quality_code
2024-01-15T08:00:00,7.42,
2024-01-15T08:15:00,7.45,
2024-01-15T08:30:00,7.51,""",
        text_help="One row per observation: timestamp, value, optional quality_code. Rows that fail to parse are listed and skipped.",
        caption="ISO timestamps (YYYY-MM-DDTHH:MM:SS). quality_code column optional.",
    )

    last_raw_key = f"{key_prefix}_last_raw_csv"
    parsed_key = f"{key_prefix}_parsed_rows"
    errors_key = f"{key_prefix}_parse_errors"

    if raw_csv.strip():
        if (
            st.button("Preview", type="secondary", key=f"{key_prefix}_preview_btn")
            or raw_csv != st.session_state.get(last_raw_key, "")
        ):
            valid_rows, parse_errors = parse_scalar_csv(raw_csv)
            st.session_state[parsed_key] = valid_rows
            st.session_state[errors_key] = parse_errors
            st.session_state[last_raw_key] = raw_csv

    source_tz = timezone_selector(key=f"{key_prefix}_csv_timezone", label="CSV timezone")

    if st.session_state.get(parsed_key) or st.session_state.get(errors_key):
        if st.session_state.get(errors_key):
            st.warning(f"{len(st.session_state[errors_key])} rows had parse errors and will be skipped.")
            with st.expander("Parse errors"):
                for err in st.session_state[errors_key]:
                    st.text(f"Row {err['row']}: {err['error']}")
        if st.session_state.get(parsed_key):
            rows = st.session_state[parsed_key]
            preview_df = build_scalar_preview_df(rows, source_tz)
            st.dataframe(preview_df, width="stretch", hide_index=True)
            st.caption(
                f"{len(rows)} valid rows total. Showing first {min(len(rows), SCALAR_PREVIEW_MAX_ROWS)}."
            )

    st.markdown("---")

    valid_rows = st.session_state.get(parsed_key, [])
    required = _required_fields_for_identity(identity, parameter_name, unit_name)
    _submit_tabular_block(
        key_prefix=key_prefix,
        lookups=lookups,
        identity=identity,
        parameter_name=parameter_name,
        unit_name=unit_name,
        valid_items=valid_rows,
        required=required,
        parsed_key=parsed_key,
        errors_key=errors_key,
        last_raw_key=last_raw_key,
        items_key="values",
        build_items_fn=lambda rows: build_scalar_values_payload(rows, source_tz),
        submit_fn=submit_fn,
        success_prefix="",
    )


# ---------------------------------------------------------------------------
# Vector
# ---------------------------------------------------------------------------


def vector_ingest_block(
    *,
    key_prefix: str,
    lookups: dict,
    submit_fn: Callable[[str, dict], dict],
    context: Context = "sensor",
) -> None:
    """Render the vector / spectral ingest UI and submit via ``submit_fn(mode, payload)``."""
    del context
    ensure_state(key_prefix, "parsed", "parse_errors")

    parameters_lookup = lookups["parameters"]
    units_lookup = lookups["units"]
    axes_lookup = lookups["binning_axes"]
    provenance_name = sensor_provenance_name(lookups)

    with st.container(border=True):
        st.subheader("Channel Identity")
        identity = render_channel_identity_header(
            key_prefix=key_prefix,
            lookups=lookups,
            tag_placeholder="e.g. PLC1.PSD_sensor",
        )
        parameter_name, unit_name = _parameter_unit_selects(
            key_prefix, parameters_lookup, units_lookup, identity["model_id"]
        )
        col4, col5 = st.columns(2)
        with col4:
            st.markdown(f"**Data Provenance:** {provenance_name}")
        with col5:
            vector_axis_id, vector_n_bins = render_axis_select(
                "Spectral / Distribution Axis",
                f"{key_prefix}_axis",
                axes_lookup,
            )

    if vector_axis_id and vector_n_bins > 0:
        st.info(
            f"CSV format: timestamp, bin_0, bin_1, ..., bin_{vector_n_bins - 1} "
            f"({vector_n_bins} value columns). First row may be a header."
        )

    raw_csv = render_csv_input_block(
        key_prefix=key_prefix,
        placeholder="""timestamp,bin_0,bin_1,...
2024-01-15T08:00:00,0.1,0.2,0.3,...
2024-01-15T08:15:00,0.15,0.25,0.35,...""",
        text_help="One row per observation: timestamp then one value per bin of the selected axis. Missing bins are padded with blanks, extra ones are truncated.",
    )

    last_raw_key = f"{key_prefix}_last_raw_csv"
    parsed_key = f"{key_prefix}_parsed"
    errors_key = f"{key_prefix}_parse_errors"

    if raw_csv.strip() and vector_axis_id:
        if (
            st.button("Preview", type="secondary", key=f"{key_prefix}_preview_btn")
            or raw_csv != st.session_state.get(last_raw_key, "")
        ):
            observations, parse_errors = parse_vector_csv(raw_csv, vector_n_bins)
            st.session_state[parsed_key] = observations
            st.session_state[errors_key] = parse_errors
            st.session_state[last_raw_key] = raw_csv

    source_tz = timezone_selector(key=f"{key_prefix}_csv_timezone", label="CSV timezone")

    if st.session_state.get(parsed_key) or st.session_state.get(errors_key):
        if st.session_state.get(errors_key):
            st.warning(f"{len(st.session_state[errors_key])} parsing issues found.")
            with st.expander("Parse errors"):
                for err in st.session_state[errors_key]:
                    st.text(err)
        if st.session_state.get(parsed_key):
            observations = st.session_state[parsed_key]
            preview_df, display_bins = build_vector_preview_df(
                observations, vector_n_bins, source_tz
            )
            st.dataframe(preview_df, width="stretch", hide_index=True)
            st.caption(
                f"Showing first {min(len(observations), VECTOR_PREVIEW_MAX_OBS)} of {len(observations)} "
                f"observations and first {display_bins} of {vector_n_bins} bins."
            )

    st.markdown("---")

    valid_obs = st.session_state.get(parsed_key, [])
    required = _required_fields_for_identity(
        identity, parameter_name, unit_name, {"Axis": vector_axis_id}
    )
    _submit_tabular_block(
        key_prefix=key_prefix,
        lookups=lookups,
        identity=identity,
        parameter_name=parameter_name,
        unit_name=unit_name,
        valid_items=valid_obs,
        required=required,
        parsed_key=parsed_key,
        errors_key=errors_key,
        last_raw_key=last_raw_key,
        items_key="observations",
        build_items_fn=lambda obs: build_vector_observations_payload(obs, source_tz),
        submit_fn=submit_fn,
        extra_fields={"binning_axis_id": vector_axis_id},
    )


# ---------------------------------------------------------------------------
# Matrix
# ---------------------------------------------------------------------------


def matrix_ingest_block(
    *,
    key_prefix: str,
    lookups: dict,
    submit_fn: Callable[[str, dict], dict],
    context: Context = "sensor",
) -> None:
    """Render the matrix / 2D-distribution ingest UI and submit via ``submit_fn(mode, payload)``."""
    del context
    ensure_state(key_prefix, "parsed", "parse_errors")

    parameters_lookup = lookups["parameters"]
    units_lookup = lookups["units"]
    axes_lookup = lookups["binning_axes"]
    provenance_name = sensor_provenance_name(lookups)

    with st.container(border=True):
        st.subheader("Channel Identity")
        identity = render_channel_identity_header(
            key_prefix=key_prefix,
            lookups=lookups,
            tag_placeholder="e.g. PLC1.PSD_sensor",
        )
        parameter_name, unit_name = _parameter_unit_selects(
            key_prefix, parameters_lookup, units_lookup, identity["model_id"]
        )
        st.markdown(f"**Data Provenance:** {provenance_name}")

    axis_col1, axis_col2 = st.columns(2)
    with axis_col1:
        matrix_row_axis_id, matrix_n_row_bins = render_axis_select(
            "Row Axis", f"{key_prefix}_row_axis", axes_lookup
        )
    with axis_col2:
        matrix_col_axis_id, matrix_n_col_bins = render_axis_select(
            "Column Axis", f"{key_prefix}_col_axis", axes_lookup
        )

    if matrix_row_axis_id and matrix_col_axis_id:
        total_values = matrix_n_row_bins * matrix_n_col_bins
        st.info(
            f"CSV columns: timestamp + {total_values} values "
            f"(row-major: r0c0, r0c1, ..., r{matrix_n_row_bins - 1}c{matrix_n_col_bins - 1})"
        )

    raw_csv = render_csv_input_block(
        key_prefix=key_prefix,
        placeholder=f"""timestamp,r0c0,r0c1,...,r0c{matrix_n_col_bins - 1},r1c0,...
2024-01-15T08:00:00,0.1,0.2,...
2024-01-15T08:15:00,0.15,0.25,...""",
        text_help="One row per observation: timestamp then the matrix flattened row-major (r0c0, r0c1, ...). Short rows are padded, long ones truncated.",
    )

    last_raw_key = f"{key_prefix}_last_raw_csv"
    parsed_key = f"{key_prefix}_parsed"
    errors_key = f"{key_prefix}_parse_errors"

    if raw_csv.strip() and matrix_row_axis_id and matrix_col_axis_id:
        if (
            st.button("Preview", type="secondary", key=f"{key_prefix}_preview_btn")
            or raw_csv != st.session_state.get(last_raw_key, "")
        ):
            observations, parse_errors = parse_matrix_csv(
                raw_csv, matrix_n_row_bins, matrix_n_col_bins
            )
            st.session_state[parsed_key] = observations
            st.session_state[errors_key] = parse_errors
            st.session_state[last_raw_key] = raw_csv

    source_tz = timezone_selector(key=f"{key_prefix}_csv_timezone", label="CSV timezone")

    if st.session_state.get(parsed_key) or st.session_state.get(errors_key):
        if st.session_state.get(errors_key):
            st.warning(f"{len(st.session_state[errors_key])} parsing issues found.")
            with st.expander("Parse errors"):
                for err in st.session_state[errors_key]:
                    st.text(err)
        if st.session_state.get(parsed_key):
            observations = st.session_state[parsed_key]
            preview_df, shown_r, shown_c = build_matrix_preview_df(
                observations, matrix_n_row_bins, matrix_n_col_bins, source_tz
            )
            st.dataframe(preview_df, width="stretch", hide_index=True)
            total_obs = len(observations)
            shown_obs = min(total_obs, MATRIX_PREVIEW_MAX_OBS)
            is_capped = (
                total_obs > shown_obs
                or matrix_n_row_bins > shown_r
                or matrix_n_col_bins > shown_c
            )
            if is_capped:
                st.caption(
                    f"Showing first {shown_obs} of {total_obs} observations and "
                    f"first {shown_r}×{shown_c} cells of full "
                    f"{matrix_n_row_bins}×{matrix_n_col_bins} matrix "
                    f"({matrix_n_row_bins * matrix_n_col_bins} values/observation)."
                )
            else:
                st.caption(
                    f"Showing all {total_obs} observations "
                    f"with full {matrix_n_row_bins}×{matrix_n_col_bins} matrix."
                )

    st.markdown("---")

    valid_obs = st.session_state.get(parsed_key, [])
    required = _required_fields_for_identity(
        identity,
        parameter_name,
        unit_name,
        {"Row Axis": matrix_row_axis_id, "Column Axis": matrix_col_axis_id},
    )
    _submit_tabular_block(
        key_prefix=key_prefix,
        lookups=lookups,
        identity=identity,
        parameter_name=parameter_name,
        unit_name=unit_name,
        valid_items=valid_obs,
        required=required,
        parsed_key=parsed_key,
        errors_key=errors_key,
        last_raw_key=last_raw_key,
        items_key="observations",
        build_items_fn=lambda obs: build_matrix_observations_payload(obs, source_tz),
        submit_fn=submit_fn,
        extra_fields={"row_axis_id": matrix_row_axis_id, "col_axis_id": matrix_col_axis_id},
    )


# ---------------------------------------------------------------------------
# Image
# ---------------------------------------------------------------------------


def image_ingest_block(
    *,
    key_prefix: str,
    lookups: dict,
    submit_fn: Callable[..., dict],
    context: Context = "sensor",
    allow_folder: bool = False,
) -> None:
    """Render the image ingest UI and submit via ``submit_fn(**kwargs)``."""
    del context, allow_folder  # reserved for Wave F3

    parameters_lookup = lookups["parameters"]
    units_lookup = lookups["units"]

    with st.container(border=True):
        st.subheader("Channel Identity")
        identity = render_channel_identity_header(
            key_prefix=key_prefix,
            lookups=lookups,
            tag_placeholder="e.g. PLC1.cam",
            image_layout=True,
        )
        img_parameter_name, img_unit_name = _parameter_unit_selects(
            key_prefix, parameters_lookup, units_lookup, identity["model_id"]
        )

    with st.container(border=True):
        st.subheader("Timestamp")
        col1, col2 = st.columns(2)
        with col1:
            img_date = st.date_input(
                "Measurement date",
                value=local_now().date(),
                key=f"{key_prefix}_date",
                help=describe("Observation", "timestamp"),
            )
        with col2:
            img_time = st.time_input(
                "Measurement time",
                value=local_now().time().replace(second=0, microsecond=0),
                key=f"{key_prefix}_time",
                help=describe("Observation", "timestamp"),
            )
        col_tz1, col_tz2 = st.columns([2, 2])
        with col_tz1:
            img_source_tz = timezone_selector(
                key=f"{key_prefix}_timezone",
                label="Timezone",
                help="Timezone of the measurement time above. It will be converted to UTC on submit.",
            )
            img_local_dt = datetime.combine(img_date, img_time)
            img_timestamp = img_local_dt.replace(tzinfo=img_source_tz).astimezone(timezone.utc)
            img_utc_preview = format_utc_preview(img_local_dt, img_source_tz)
        with col_tz2:
            st.markdown("**UTC timestamp**")
            st.caption(img_utc_preview)

    with st.container(border=True):
        st.subheader("Image File")
        uploaded_image = st.file_uploader(
            "Select image file",
            type=["jpg", "jpeg", "png", "tif", "tiff", "bmp"],
            key=f"{key_prefix}_upload",
            help="The picked image is previewed here and only written to the image store when you click Upload Image.",
        )

        if uploaded_image is not None:
            image_bytes = (
                uploaded_image.getvalue()
                if hasattr(uploaded_image, "getvalue")
                else uploaded_image.read()
            )
            st.image(
                uploaded_image,
                caption=uploaded_image.name,
                width=300,
            )
            img_preview_df = pd.DataFrame(
                [
                    {
                        "file": uploaded_image.name,
                        "size_kb": round(len(image_bytes) / 1024, 1),
                        "timestamp": img_local_dt.isoformat(timespec="seconds"),
                        "UTC timestamp": img_utc_preview,
                    }
                ]
            )
            st.dataframe(img_preview_df, width="stretch", hide_index=True)

            img_quality_code = st.number_input(
                "Quality code (optional)",
                value=None,
                min_value=0,
                step=1,
                key=f"{key_prefix}_qc",
                help=describe("ValueImage", "quality_code"),
            )

            img_das_name = identity["das_name"]
            img_tag = identity["tag"]
            img_equipment_name = identity["equipment_name"]
            img_signal_interface_name = identity["signal_interface_name"]
            if identity["mode"] == MODE_TAGGED:
                img_has_required = all(
                    [img_das_name, img_tag, img_signal_interface_name, img_parameter_name, img_unit_name]
                )
            else:
                img_has_required = all(
                    [img_das_name, img_equipment_name, img_signal_interface_name, img_parameter_name, img_unit_name]
                )

            if st.button(
                "Upload Image",
                type="primary",
                key=f"{key_prefix}_submit",
                disabled=not img_has_required,
            ):
                try:
                    with st.spinner("Uploading..."):
                        result = submit_fn(
                            das_name=img_das_name,
                            tag=img_tag,
                            equipment_name=img_equipment_name,
                            signal_interface_name=img_signal_interface_name,
                            channel_kind="value",
                            parameter_name=img_parameter_name or "",
                            unit_name=img_unit_name or "",
                            timestamp=img_timestamp.isoformat(),
                            image_bytes=image_bytes,
                            filename=uploaded_image.name,
                            quality_code=img_quality_code,
                            data_provenance_kind_id=1,
                        )
                    st.success(f"Image stored at **{result['storage_path']}**")
                    st.info(
                        f"Channel ID: {result['channel_id']} | ValueImage ID: {result['value_image_id']}"
                    )
                except APIError as e:
                    st.error(explain(e, action="uploaded"))
        else:
            st.info("Select an image file to upload.")
