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
    HELP_PROCESSING,
    MODE_TAGGED,
    build_matrix_observations_payload,
    build_scalar_values_payload,
    build_sensor_ingest_payload,
    build_vector_observations_payload,
    ensure_state,
    missing_hint as _missing_hint,
    parse_matrix_csv,
    parse_scalar_csv,
    parse_vector_csv,
    render_axis_select,
    render_channel_identity_header,
    render_csv_input_block,
    render_processing_degree_select,
    sensor_provenance_name,
)
from app.components.kind_select import select_or_none
from app.components.param_unit import units_for_parameter
from app.components.schema_registry import describe
from app.components.timezone_select import timezone_selector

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
    success_prefix: str = "✅ ",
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
            st.error(f"Ingest failed: {e.message}")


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
    processing_degrees_lookup = lookups["operation_kinds"]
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
        col4, col5 = st.columns(2)
        with col4:
            st.markdown(f"**Data Provenance:** {provenance_name}")
        with col5:
            render_processing_degree_select(
                key_prefix,
                processing_degrees_lookup,
                help_text=HELP_PROCESSING or "Auto-created if new channel",
            )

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
            preview_df = pd.DataFrame(st.session_state[parsed_key][:20])
            st.dataframe(preview_df, use_container_width=True)
            st.caption(f"{len(st.session_state[parsed_key])} valid rows total. Showing first 20.")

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
    processing_degrees_lookup = lookups["operation_kinds"]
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
        col4, col5, col6 = st.columns(3)
        with col4:
            st.markdown(f"**Data Provenance:** {provenance_name}")
        with col5:
            render_processing_degree_select(key_prefix, processing_degrees_lookup)
        with col6:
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

    if st.session_state.get(parsed_key) or st.session_state.get(errors_key):
        if st.session_state.get(errors_key):
            st.warning(f"{len(st.session_state[errors_key])} parsing issues found.")
            with st.expander("Parse errors"):
                for err in st.session_state[errors_key]:
                    st.text(err)
        if st.session_state.get(parsed_key):
            preview_data = []
            display_bins = min(vector_n_bins, 10)
            for obs in st.session_state[parsed_key][:5]:
                row: dict[str, Any] = {"timestamp": obs["timestamp"]}
                for i in range(display_bins):
                    row[f"bin_{i}"] = obs["bin_values"][i] if i < len(obs["bin_values"]) else None
                preview_data.append(row)
            preview_df = pd.DataFrame(preview_data)
            st.dataframe(preview_df, use_container_width=True)
            st.caption(
                f"Showing first {min(len(st.session_state[parsed_key]), 5)} observations "
                f"and first {display_bins} bins of {vector_n_bins}"
            )

    st.markdown("---")
    source_tz = timezone_selector(key=f"{key_prefix}_csv_timezone", label="CSV timezone")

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
    processing_degrees_lookup = lookups["operation_kinds"]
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
        col4, col5, col6 = st.columns(3)
        with col4:
            st.markdown(f"**Data Provenance:** {provenance_name}")
        with col5:
            render_processing_degree_select(key_prefix, processing_degrees_lookup)
        with col6:
            st.markdown("&nbsp;")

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

    if st.session_state.get(parsed_key) or st.session_state.get(errors_key):
        if st.session_state.get(errors_key):
            st.warning(f"{len(st.session_state[errors_key])} parsing issues found.")
            with st.expander("Parse errors"):
                for err in st.session_state[errors_key]:
                    st.text(err)
        if st.session_state.get(parsed_key):
            preview_data = []
            for obs in st.session_state[parsed_key]:
                row: dict[str, Any] = {"timestamp": obs["timestamp"]}
                for r in range(matrix_n_row_bins):
                    for c in range(matrix_n_col_bins):
                        row[f"r{r}c{c}"] = (
                            obs["matrix"][r][c]
                            if r < len(obs["matrix"]) and c < len(obs["matrix"][r])
                            else None
                        )
                preview_data.append(row)
            preview_df = pd.DataFrame(preview_data)
            st.dataframe(preview_df, use_container_width=True)
            st.caption(
                f"Showing all {len(st.session_state[parsed_key])} observations "
                f"with full {matrix_n_row_bins}×{matrix_n_col_bins} matrix"
            )

    st.markdown("---")
    source_tz = timezone_selector(key=f"{key_prefix}_csv_timezone", label="CSV timezone")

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
                key=f"{key_prefix}_date",
                help=describe("Observation", "timestamp"),
            )
        with col2:
            img_time = st.time_input(
                "Measurement time",
                key=f"{key_prefix}_time",
                help=describe("Observation", "timestamp"),
            )
        col_tz1, col_tz2 = st.columns([1, 3])
        with col_tz1:
            img_source_tz = timezone_selector(
                key=f"{key_prefix}_timezone",
                label="Timezone",
                help="Timezone of the measurement time above. It will be converted to UTC on submit.",
            )
            img_timestamp = (
                datetime.combine(img_date, img_time).replace(tzinfo=img_source_tz).astimezone(timezone.utc)
            )
        with col_tz2:
            st.caption(" ")

    with st.container(border=True):
        st.subheader("Image File")
        uploaded_image = st.file_uploader(
            "Select image file",
            type=["jpg", "jpeg", "png", "tif", "tiff", "bmp"],
            key=f"{key_prefix}_upload",
            help="The picked image is previewed here and only written to the image store when you click Upload Image.",
        )

        if uploaded_image is not None:
            image_bytes = uploaded_image.read()
            st.image(
                uploaded_image,
                caption=uploaded_image.name,
                use_container_width=False,
                width=300,
            )
            st.caption(f"File: {uploaded_image.name} | Size: {len(image_bytes) / 1024:.1f} KB")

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
                    st.success(f"✅ Image stored at **{result['storage_path']}**")
                    st.info(
                        f"Channel ID: {result['channel_id']} | ValueImage ID: {result['value_image_id']}"
                    )
                except APIError as e:
                    st.error(f"Upload failed: {e.message}")
        else:
            st.info("Select an image file to upload.")
