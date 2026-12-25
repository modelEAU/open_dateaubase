from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePath
from typing import TypeVar

import pandas as pd
import yaml

from table_import import config
from table_import.api_client import ConfigValidationError, DateaubaseClient
from table_import.clock import EPOCH, UTC, Window, parse_instant
from table_import.data_file import (
    DataFile,
    SpectroFile,
    extract_image_timestamp,
    get_file_reader,
)
from table_import.file_base import ResolvedStatusMap
from table_import.pilEAUte_scada_source import PilEAUteSCADASource, _build_scada_engine
from table_import.tables import ValueTable

logger = logging.getLogger("table_import")

_T = TypeVar("_T")
_S = TypeVar("_S")


class ImportFailed(Exception):
    """Raised at the end of a run in which some variables could not be imported."""


def _quality_code(code: object) -> int | None:
    return None if pd.isna(code) else int(code)


def build_api_payload(df: ValueTable, conversion_factor: float) -> list[dict]:
    """Convert rows to API value dicts, oldest first, applying ``conversion_factor``.

    Rows without a value are left out. This is the one place the factor is applied.
    """
    rows = df.dropna(subset=["Value"]).sort_values("Timestamp", kind="stable")
    return [
        {
            "timestamp": timestamp.to_pydatetime().isoformat(),
            "value": value * conversion_factor,
            "quality_code": _quality_code(code),
        }
        for timestamp, value, code in zip(rows["Timestamp"], rows["Value"], rows["QualityCode"])
    ]


def distinct_instants(rows: pd.DataFrame, label: str) -> pd.DataFrame:
    """The rows with a value, oldest first, one per instant: the first one in the order given.

    Rows left out that hold another value than the one kept are reported.
    """
    rows = rows.dropna(subset=["Value"]).sort_values("Timestamp", kind="stable")
    repeated = rows["Timestamp"].duplicated()
    if repeated.any():
        kept = rows[~repeated].set_index("Timestamp")["Value"]
        dropped = rows[repeated]
        differs = dropped["Value"].to_numpy() != kept.reindex(dropped["Timestamp"]).to_numpy()
        if differs.any():
            print(
                f"[WARNING] {label}: {int(differs.sum())} rows share an instant with an earlier row "
                f"but hold another value, and are left out (first at {dropped['Timestamp'][differs].iloc[0]})"
            )
    return rows[~repeated]


_INGEST_CHUNK_SIZE = 5_000
_VECTOR_CHUNK_SIZE = 100  # vector observations are large (221 bins each)


def ingest_via_api(
    client: DateaubaseClient,
    *,
    mode: str,
    das_name: str,
    tag: str | None,
    signal_port_type: str,
    parent_tag: str | None,
    equipment_name: str | None,
    parameter_name: str,
    unit_name: str,
    data_provenance_id: int,
    payload: list[dict],
    label: str,
    signal_interface_name: str,
    dry_run: bool = False,
) -> None:
    """Send payload to the appropriate ingest endpoint in chunks and log the result.

    The payload goes oldest first, so a failure part-way leaves the stored rows
    all older than the unsent ones.
    """
    if dry_run:
        print(f"[DRY RUN] {label}: would send {len(payload)} rows to API")
        return

    total_written = 0
    channel_id = None
    for i in range(0, max(len(payload), 1), _INGEST_CHUNK_SIZE):
        chunk = payload[i : i + _INGEST_CHUNK_SIZE]
        if not chunk:
            break
        if mode == "tagged":
            result = client.ingest_sensor_values(
                das_name=das_name,
                tag=tag,
                signal_port_type=signal_port_type,
                parent_tag=parent_tag,
                parameter_name=parameter_name,
                unit_name=unit_name,
                data_provenance_id=data_provenance_id,
                values=chunk,
                signal_interface_name=signal_interface_name,
            )
        else:
            result = client.ingest_sensor_values_tagless(
                das_name=das_name,
                equipment_name=equipment_name,
                parameter_name=parameter_name,
                unit_name=unit_name,
                data_provenance_id=data_provenance_id,
                values=chunk,
                signal_interface_name=signal_interface_name,
            )
        total_written += result["rows_written"]
        channel_id = result["channel_id"]
    print(
        f"{label}: wrote {total_written} rows -> channel_id={channel_id}"
    )


# Skip files whose mtime predates the import floor by more than this margin.
# The margin absorbs clock skew / timezone differences between the file server
# and the DB watermark so a file that could still hold new rows is never skipped.
_STALE_FILE_MARGIN_S = 86400.0  # 1 day

# Optional wall-clock budget for a single import run. Set from the
# IMPORTER_MAX_SECONDS env var at the start of main(). Once it is spent, a
# source sends what lies before its first unread file and stops reading there,
# so the next run resumes without a gap. 0/unset = no limit.
_DEADLINE: float | None = None


def _past_deadline() -> bool:
    return _DEADLINE is not None and time.monotonic() > _DEADLINE


def _list_candidate_files(
    directory: str,
    extension: str,
    filename_contains: str | None,
    floor: datetime | None,
) -> list[str]:
    """List matching files in ``directory``.

    With ``floor`` (the earliest instant the run can load), files last modified
    clearly before it are skipped: a file whose mtime predates the floor cannot
    contain rows at/after it, since newer data would have bumped the mtime, so
    skipping it avoids a needless full read over the (slow) SMB share. One
    os.scandir pass provides the mtime with no extra round-trips. Files that
    can't be stat'd are kept. Exact row-level filtering still happens
    downstream, so this only ever skips reads.
    """
    floor_ts = floor.timestamp() if floor is not None else 0.0
    cutoff = floor_ts - _STALE_FILE_MARGIN_S if floor_ts > 0 else 0.0
    out: list[str] = []
    with os.scandir(directory) as it:
        for entry in it:
            name = entry.name
            if extension not in name:
                continue
            if filename_contains is not None and filename_contains not in name:
                continue
            if cutoff > 0:
                try:
                    if entry.stat().st_mtime < cutoff:
                        continue
                except OSError:
                    pass  # keep the file if its mtime can't be read
            out.append(entry.path)
    return out


def _in_time_order(sources: list[_S], first: Callable[[_S], datetime | None]) -> list[tuple[datetime, _S]]:
    """The sources that hold rows, oldest first.

    Order is by the time of the first row, then by name. A source that cannot
    be read raises, so that nothing is sent past it.
    """
    heads = [(head, source) for source in sources if (head := first(source)) is not None]
    return sorted(heads, key=lambda pair: (pair[0], str(getattr(pair[1], "filepath", ""))))


def _read_until_budget(
    ordered: list[tuple[datetime, _S]],
    read: Callable[[_S], _T],
    count_before: Callable[[list[_T], datetime], int],
) -> tuple[list[_T], datetime | None]:
    """Read sources oldest first; once the time budget is spent, stop at the first point where
    something can be sent.

    Returns what was read and, if reading stopped early, the first time of the
    unread sources: only rows before it may be sent. Reading continues past the
    budget until at least one row lies before that point, so every run makes progress.
    """
    read_so_far: list[_T] = []
    for index, (_, source) in enumerate(ordered):
        read_so_far.append(read(source))
        if index + 1 == len(ordered) or not _past_deadline():
            continue
        unread_from = ordered[index + 1][0]
        if count_before(read_so_far, unread_from) > 0:
            print(
                f"[TIME BUDGET] stopped after {index + 1} of {len(ordered)} files "
                "(IMPORTER_MAX_SECONDS reached)"
            )
            return read_so_far, unread_from
    return read_so_far, None


def _get_file_values(
    variable: config.BaseVariable,
    file_structure,
    file_reader_class: type[DataFile],
    window: Window,
    *,
    skip_stale: bool = True,
    status_map: ResolvedStatusMap | None = None,
) -> ValueTable:
    """The rows with a value of every file of a variable that lie in the window, oldest first."""
    filepaths = _list_candidate_files(
        str(PurePath(variable.directory_path)),
        file_structure.extension,
        variable.filename_contains,
        window.lower if skip_stale else None,
    )
    files = [
        file_reader_class(
            filepath=filepath,
            file_structure=file_structure,
            variable=variable,
            resume=window.after,
            status_map=status_map,
        )
        for filepath in filepaths
    ]
    ordered = _in_time_order(files, lambda file: file.get_first_date())

    def read(file: DataFile) -> pd.DataFrame:
        values = file.values
        return values[window.select(values["Timestamp"])].dropna(subset=["Value"])

    frames, unread_from = _read_until_budget(
        ordered,
        read,
        lambda frames, cutoff: sum(int((frame["Timestamp"] < cutoff).sum()) for frame in frames),
    )
    frames = [frame for frame in frames if not frame.empty]
    if not frames:
        return ValueTable(pd.DataFrame(columns=ValueTable.acceptable_columns))
    rows = pd.concat(frames, axis=0)
    if unread_from is not None:
        rows = rows[rows["Timestamp"] < unread_from]
    return ValueTable(rows.sort_values("Timestamp", kind="stable").reset_index(drop=True))


def _service_token() -> str | None:
    """The service token from ``API_SERVICE_TOKEN``, else from the file ``API_SERVICE_TOKEN_FILE`` names."""
    token = os.environ.get("API_SERVICE_TOKEN")
    if token:
        return token
    path = os.environ.get("API_SERVICE_TOKEN_FILE")
    if path and Path(path).is_file():
        return Path(path).read_text(encoding="utf-8").strip() or None
    return None


def _warn(label: str, message: str) -> None:
    print(f"[WARNING] {label}: {message}")
    logger.warning("%s: %s", label, message)


def _print_dry_run(
    client: DateaubaseClient,
    run: _Run,
    label: str,
    source_cfg,
    variable,
    action: str,
    value_type_id: int = 1,
) -> None:
    """Print what importing ``variable`` would do. Sends only GET requests."""
    channel_id, notes = client.preview_channel(
        das_name=source_cfg.das_name,
        signal_interface_name=source_cfg.signal_interface_name,
        tag=getattr(variable, "tag", None),
        equipment_name=getattr(variable, "equipment_name", None),
        signal_port_type=variable.signal_port_type,
        parent_tag=getattr(variable, "parent_tag", None),
        parameter_name=variable.parameter_name,
        unit_name=variable.destination_unit_name,
        data_provenance_id=run.provenance_id(client, variable, label),
        value_type_id=value_type_id,
    )
    for note in notes:
        print(f"[WARNING] {label}: {note}")
    channel = "new channel" if channel_id is None else f"channel_id={channel_id}"
    print(f"[DRY RUN] {label}: {channel}, would {action}")


@dataclass
class _Run:
    """What one run of the importer works with, and what failed in it."""

    min_instant: datetime | None = None
    wiring_valid_from: str | None = None
    reload_from: datetime | None = None
    reload_to: datetime | None = None
    dry_run: bool = False
    failed: list[str] = field(default_factory=list)
    provenance_ids: dict[int, int] = field(default_factory=dict)
    status_maps: dict[int, ResolvedStatusMap] = field(default_factory=dict)

    @property
    def reloading(self) -> bool:
        return self.reload_from is not None or self.reload_to is not None

    def provenance_id(
        self, client: DateaubaseClient, variable: config.BaseVariable, label: str
    ) -> int:
        key = id(variable)
        if key not in self.provenance_ids:
            try:
                prov_id, warning = client.resolve_data_provenance(variable.data_provenance)
            except ConfigValidationError as exc:
                raise ConfigValidationError(f"{label}: {exc}") from None
            if warning:
                _warn(label, warning)
            self.provenance_ids[key] = prov_id
        return self.provenance_ids[key]

    def resolved_status_map(
        self,
        client: DateaubaseClient,
        status_map: config.StatusMap | None,
        source_name: str,
    ) -> ResolvedStatusMap | None:
        if status_map is None:
            return None
        key = id(status_map)
        if key not in self.status_maps:
            self.status_maps[key] = _resolve_status_map(client, status_map, source_name)
        return self.status_maps[key]

    def window(self, client: DateaubaseClient, channel_id: int) -> Window:
        """The instants this run may send for a channel.

        Normally everything after the channel's last stored row. A reload ignores
        that row and takes the requested period instead.
        """
        starts = [t for t in (self.min_instant, self.reload_from) if t is not None]
        start = max(starts) if starts else None
        if self.reloading:
            return Window(start=start, end=self.reload_to)
        last = client.get_last_timestamp(channel_id=channel_id)
        return Window(after=max(last, EPOCH) if last is not None else EPOCH, start=start)

    def fail(self, label: str, error: Exception) -> None:
        """Record that a variable could not be imported, and why."""
        print(f"[ERROR] {label}: {type(error).__name__}: {error}")
        logger.error("import of %s failed", label, exc_info=error)
        self.failed.append(label)

    @contextmanager
    def variable(self, label: str) -> Iterator[None]:
        """Run one variable's import; a failure is recorded and the run goes on."""
        try:
            yield
        except Exception as error:
            self.fail(label, error)


def _resolve_status_map(
    client: DateaubaseClient,
    status_map: config.StatusMap,
    source_name: str,
) -> ResolvedStatusMap:
    """Resolve every quality code name (or legacy numeric ID) in a StatusMap."""
    resolved_map: dict[str, int | None] = {}
    for status_key, code_ref in status_map.map.items():
        field_label = f"{source_name} (status_map.map[{status_key!r}])"
        try:
            code_id, warning = client.resolve_quality_code(code_ref)
        except ConfigValidationError as exc:
            raise ConfigValidationError(f"{field_label}: {exc}") from None
        if warning:
            _warn(field_label, warning)
        resolved_map[status_key] = code_id
    default_label = f"{source_name} (status_map.default_quality_code)"
    try:
        default_id, default_warning = client.resolve_quality_code(status_map.default_quality_code)
    except ConfigValidationError as exc:
        raise ConfigValidationError(f"{default_label}: {exc}") from None
    if default_warning:
        _warn(default_label, default_warning)
    return ResolvedStatusMap(
        column=status_map.column,
        map=resolved_map,
        default_quality_code=default_id,
    )


def _preflight(client: DateaubaseClient, settings: config.Config, run: _Run) -> None:
    """Validate and resolve every configured name against the API before any loading."""
    all_sources: list = (
        list(settings.file_configs)
        + list(settings.tsdb_configs)
        + list(settings.scada_sql_configs)
        + list(settings.vector_file_configs)
        + list(settings.image_folder_configs)
        + list(settings.matrix_file_configs)
    )
    for src in all_sources:
        file_structure = getattr(src, "file_structure", None)
        status_map = getattr(file_structure, "status_map", None)
        if status_map is not None:
            run.status_maps[id(status_map)] = _resolve_status_map(client, status_map, src.name)
        for variable in src.variables:
            label = f"{src.name}/{variable.name}"
            client.validate_parameter_unit_pair(
                parameter_name=variable.parameter_name,
                unit_name=variable.destination_unit_name,
            )
            run.provenance_id(client, variable, label)


def _resolve_channel(
    client: DateaubaseClient,
    run: _Run,
    source_cfg,
    variable,
    label: str,
    value_type_id: int = 1,
) -> int:
    """The channel a variable loads into, created if it does not exist."""
    provenance_id = run.provenance_id(client, variable, label)
    if source_cfg.mode == "tagged":
        channel_id, warnings = client.resolve_channel(
            das_name=source_cfg.das_name,
            tag=variable.tag,
            signal_port_type=variable.signal_port_type,
            parent_tag=variable.parent_tag,
            parameter_name=variable.parameter_name,
            unit_name=variable.destination_unit_name,
            data_provenance_id=provenance_id,
            value_type_id=value_type_id,
            signal_interface_name=source_cfg.signal_interface_name,
        )
    else:
        channel_id, warnings = client.resolve_channel_tagless(
            das_name=source_cfg.das_name,
            equipment_name=variable.equipment_name,
            parameter_name=variable.parameter_name,
            unit_name=variable.destination_unit_name,
            data_provenance_id=provenance_id,
            value_type_id=value_type_id,
            signal_interface_name=source_cfg.signal_interface_name,
            wiring_valid_from=run.wiring_valid_from,
        )
    for w in warnings:
        print(f"[WARNING] {label}: {w}")
    return channel_id


def _send_values(
    client: DateaubaseClient,
    run: _Run,
    source_cfg,
    variable,
    label: str,
    data: ValueTable,
) -> None:
    payload = build_api_payload(distinct_instants(data, label), variable.conversion_factor)
    if not payload:
        print(f"No new data for {label}")
        return
    tagged = source_cfg.mode == "tagged"
    ingest_via_api(
        client,
        mode=source_cfg.mode,
        das_name=source_cfg.das_name,
        tag=variable.tag if tagged else None,
        signal_port_type=variable.signal_port_type if tagged else "value",
        parent_tag=variable.parent_tag if tagged else None,
        equipment_name=None if tagged else variable.equipment_name,
        parameter_name=variable.parameter_name,
        unit_name=variable.destination_unit_name,
        data_provenance_id=run.provenance_id(client, variable, label),
        payload=payload,
        label=label,
        dry_run=run.dry_run,
        signal_interface_name=source_cfg.signal_interface_name,
    )


def main(
    settings: config.Config,
    dry_run: bool = False,
    reload_from: datetime | None = None,
    reload_to: datetime | None = None,
) -> None:
    """Import sensor data from all configured sources via the REST API.

    Per-variable flow:
    1. resolve_channel / resolve_channel_tagless  → channel_id (+ log warnings)
    2. get_last_timestamp(channel_id=...)         → the time to resume after
    3. load the rows after it from the source (files / TSDB / SCADA SQL)
    4. apply conversion_factor
    5. ingest_sensor_values / ingest_sensor_values_tagless

    A variable that fails is reported and the others still run; the run then
    ends with ``ImportFailed``. With ``reload_from`` and/or ``reload_to`` (UTC
    instants) step 2 is replaced by that period: the source's rows in it are
    sent again, and the API keeps the ones it already holds.

    With ``dry_run``, steps 1-5 are replaced by read-only lookups: see
    ``_print_dry_run``.
    """
    print(datetime.now(UTC))
    api_conf = settings.api_config
    api_token = _service_token()

    run = _Run(
        min_instant=parse_instant(api_conf.min_timestamp) if api_conf.min_timestamp else None,
        wiring_valid_from=api_conf.min_timestamp,
        reload_from=reload_from,
        reload_to=reload_to,
        dry_run=dry_run,
    )
    if run.reloading:
        print(f"[RELOAD] sending the rows from {reload_from} until {reload_to} again")

    # Optional wall-clock budget so a slow source (e.g. a large file share) can
    # never run past the scheduled-task time limit and leave a zombie task: once
    # spent, a source sends what it has up to its first unread file, and the
    # next run resumes there. A reload is run by hand and has no budget.
    global _DEADLINE
    _max_seconds = float(os.environ.get("IMPORTER_MAX_SECONDS", "0") or 0)
    _DEADLINE = (time.monotonic() + _max_seconds) if _max_seconds > 0 and not run.reloading else None

    with DateaubaseClient(api_conf.api_url, token=api_token) as client:
        # Pre-flight: validate every (parameter, unit) pair and resolve every
        # data provenance and quality code name before anything is loaded.
        _preflight(client, settings, run)

        # ------------------------------------------------------------------
        # File-based sources
        # ------------------------------------------------------------------
        for file_cfg in settings.file_configs:
            file_structure = file_cfg.file_structure
            file_reader_class = get_file_reader(file_cfg.file_reader_type or file_cfg.name)
            resolved_status_map = run.resolved_status_map(
                client, file_structure.status_map, file_cfg.name
            )

            for variable in file_cfg.variables:
                label = f"{file_cfg.name}/{variable.name}"

                if dry_run:
                    _print_dry_run(
                        client,
                        run,
                        label,
                        file_cfg,
                        variable,
                        f"load from {variable.directory_path!r}",
                    )
                    continue

                with run.variable(label):
                    channel_id = _resolve_channel(client, run, file_cfg, variable, label)
                    data = _get_file_values(
                        variable,
                        file_structure,
                        file_reader_class,
                        run.window(client, channel_id),
                        skip_stale=not run.reloading,
                        status_map=resolved_status_map,
                    )
                    _send_values(client, run, file_cfg, variable, label, data)

        # ------------------------------------------------------------------
        # TSDB binary sources
        # ------------------------------------------------------------------
        for tsdb_cfg in settings.tsdb_configs:
            file_reader_class = get_file_reader("tsdb")

            for variable in tsdb_cfg.variables:
                label = f"{tsdb_cfg.name}/{variable.name}"

                if dry_run:
                    _print_dry_run(
                        client,
                        run,
                        label,
                        tsdb_cfg,
                        variable,
                        f"load from {variable.directory_path!r}",
                    )
                    continue

                with run.variable(label):
                    channel_id = _resolve_channel(client, run, tsdb_cfg, variable, label)
                    data = _get_file_values(
                        variable,
                        tsdb_cfg.tsdb_structure,
                        file_reader_class,
                        run.window(client, channel_id),
                        skip_stale=not run.reloading,
                    )
                    _send_values(client, run, tsdb_cfg, variable, label, data)

        # ------------------------------------------------------------------
        # SCADA SQL sources (always tagged)
        # ------------------------------------------------------------------
        for scada_cfg in settings.scada_sql_configs:
            try:
                scada_engine = _build_scada_engine(scada_cfg.scada_structure)
            except Exception as error:
                if dry_run:
                    raise
                for variable in scada_cfg.variables:
                    run.fail(f"{scada_cfg.name}/{variable.name}", error)
                continue

            for variable in scada_cfg.variables:
                label = f"{scada_cfg.name}/{variable.name}"

                if dry_run:
                    _print_dry_run(client, run, label, scada_cfg, variable, "query SCADA SQL")
                    continue

                with run.variable(label):
                    channel_id = _resolve_channel(client, run, scada_cfg, variable, label)
                    source = PilEAUteSCADASource(
                        structure=scada_cfg.scada_structure,
                        variable=variable,
                        engine=scada_engine,
                    )
                    data = source.get_values_since(run.window(client, channel_id))
                    _send_values(client, run, scada_cfg, variable, label, data)

        # ------------------------------------------------------------------
        # Vector file sources
        # ------------------------------------------------------------------
        for vec_cfg in settings.vector_file_configs:
            _ingest_vector_source(client, vec_cfg, run)

        # ------------------------------------------------------------------
        # Image folder sources
        # ------------------------------------------------------------------
        for img_cfg in settings.image_folder_configs:
            _ingest_image_source(client, img_cfg, run)

        # ------------------------------------------------------------------
        # Matrix file sources (stub — not yet implemented)
        # ------------------------------------------------------------------
        for mat_cfg in settings.matrix_file_configs:
            raise NotImplementedError(
                f"Matrix file ingestion not yet implemented (config: {mat_cfg.name!r}). "
                "Add a sample file to importer/test_data/ and implement the reader first."
            )

    if run.failed:
        raise ImportFailed(f"{len(run.failed)} variable(s) failed: {', '.join(run.failed)}")


def _ingest_vector_source(
    client: DateaubaseClient,
    vec_cfg: config.TaggedVectorFileConfig | config.TaglessVectorFileConfig,
    run: _Run,
) -> None:
    """Process all variables in a tagged or tagless vector file config."""
    for variable in vec_cfg.variables:
        label = f"{vec_cfg.name}/{variable.name}"

        if run.dry_run:
            if client.preview_binning_axis(axis=variable.axis) is None:
                print(
                    f"[WARNING] {label}: binning axis {variable.axis.name!r} not found, "
                    "would be created"
                )
            _print_dry_run(
                client,
                run,
                label,
                vec_cfg,
                variable,
                f"load vector files from {variable.directory_path!r}",
                value_type_id=2,
            )
            continue

        with run.variable(label):
            _ingest_vector_variable(client, vec_cfg, variable, run, label)


def _when(observation: dict) -> datetime:
    return datetime.fromisoformat(observation["timestamp"])


def _distinct_observations(observations: list[dict], label: str) -> list[dict]:
    """The observations oldest first, one per instant: the first one with a value in any bin.

    Observations left out that hold other values than the one kept are reported.
    """

    def has_value(observation: dict) -> bool:
        return any(value is not None for value in observation["bin_values"])

    at: dict[datetime, list[dict]] = {}
    for observation in sorted(observations, key=_when):
        at.setdefault(_when(observation), []).append(observation)
    kept: list[dict] = []
    differing: list[datetime] = []
    for instant, group in at.items():
        chosen = next((o for o in group if has_value(o)), group[0])
        kept.append(chosen)
        differing += [
            instant for o in group if o is not chosen and has_value(o) and o["bin_values"] != chosen["bin_values"]
        ]
    if differing:
        print(
            f"[WARNING] {label}: {len(differing)} observations share an instant with an earlier one "
            f"but hold other values, and are left out (first at {differing[0].isoformat()})"
        )
    return kept


def _ingest_vector_variable(
    client: DateaubaseClient,
    vec_cfg: config.TaggedVectorFileConfig | config.TaglessVectorFileConfig,
    variable,
    run: _Run,
    label: str,
) -> None:
    mode = vec_cfg.mode

    # 1. Find-or-create binning axis
    axis_id, created, axis_warnings = client.resolve_binning_axis(axis=variable.axis)
    if created:
        print(f"{label}: created binning axis {variable.axis.name!r} -> axis_id={axis_id}")
    for w in axis_warnings:
        print(f"[WARNING] {label}: {w}")

    # 2. Resolve channel (value_kind_id=2 for Vector)
    channel_id = _resolve_channel(client, run, vec_cfg, variable, label, value_type_id=2)

    # 3. The rows to send
    window = run.window(client, channel_id)

    # 4. Collect observations from all matching files, oldest file first
    filepaths = _list_candidate_files(
        str(PurePath(variable.directory_path)),
        vec_cfg.file_structure.extension,
        getattr(variable, "filename_contains", None),
        None if run.reloading else window.lower,
    )
    files = [SpectroFile(fp, vec_cfg.file_structure) for fp in filepaths]
    ordered = _in_time_order(files, lambda file: file.get_first_date())

    resolved_status_map = run.resolved_status_map(
        client, vec_cfg.file_structure.status_map, vec_cfg.name
    )
    batches, unread_from = _read_until_budget(
        ordered,
        lambda file: file.observations(
            window,
            bins=variable.axis.bins,
            status_map=resolved_status_map,
        ),
        lambda batches, cutoff: sum(
            1 for batch in batches for observation in batch if _when(observation) < cutoff
        ),
    )
    all_observations = [
        observation
        for batch in batches
        for observation in batch
        if unread_from is None or _when(observation) < unread_from
    ]

    if not all_observations:
        print(f"No new data for {label}")
        return

    deduped = _distinct_observations(all_observations, label)

    provenance_id = run.provenance_id(client, variable, label)
    total_written = 0
    final_channel_id = None
    for i in range(0, len(deduped), _VECTOR_CHUNK_SIZE):
        chunk = deduped[i : i + _VECTOR_CHUNK_SIZE]
        if mode == "tagged":
            result = client.ingest_vector_observations(
                das_name=vec_cfg.das_name,
                tag=variable.tag,
                signal_port_type=variable.signal_port_type,
                parameter_name=variable.parameter_name,
                unit_name=variable.destination_unit_name,
                binning_axis_id=axis_id,
                data_provenance_id=provenance_id,
                observations=chunk,
                signal_interface_name=vec_cfg.signal_interface_name,
            )
        else:
            result = client.ingest_vector_observations_tagless(
                das_name=vec_cfg.das_name,
                equipment_name=variable.equipment_name,
                parameter_name=variable.parameter_name,
                unit_name=variable.destination_unit_name,
                binning_axis_id=axis_id,
                data_provenance_id=provenance_id,
                observations=chunk,
                signal_interface_name=vec_cfg.signal_interface_name,
            )
        total_written += result["rows_written"]
        final_channel_id = result["channel_id"]
    print(
        f"{label}: wrote {total_written} observations -> channel_id={final_channel_id}"
    )


def _ingest_image_source(
    client: DateaubaseClient,
    img_cfg: config.TaggedImageFolderConfig | config.TaglessImageFolderConfig,
    run: _Run,
) -> None:
    """Process all variables in a tagged or tagless image folder config."""
    for variable in img_cfg.variables:
        label = f"{img_cfg.name}/{variable.name}"

        if run.dry_run:
            _print_dry_run(
                client,
                run,
                label,
                img_cfg,
                variable,
                f"scan image folder {variable.directory_path!r}",
                value_type_id=4,
            )
            continue

        with run.variable(label):
            _ingest_image_variable(client, img_cfg, variable, run, label)


def _ingest_image_variable(
    client: DateaubaseClient,
    img_cfg: config.TaggedImageFolderConfig | config.TaglessImageFolderConfig,
    variable,
    run: _Run,
    label: str,
) -> None:
    mode = img_cfg.mode

    # 1. Resolve channel (value_type_id=4 for Image channels)
    channel_id = _resolve_channel(client, run, img_cfg, variable, label, value_type_id=4)

    # 2. The rows to send
    window = run.window(client, channel_id)

    # 3. List image files and date them
    structure = img_cfg.folder_structure
    extensions = tuple(ext.lower() for ext in structure.extensions)
    filepaths = [
        os.path.join(variable.directory_path, fname)
        for fname in os.listdir(variable.directory_path)
        if os.path.splitext(fname)[1].lower() in extensions
    ]
    dated: list[tuple[datetime, str]] = []
    for fp in filepaths:
        ts_utc = extract_image_timestamp(fp, structure, window.after)
        if ts_utc is None:
            print(f"[WARNING] {label}: could not extract timestamp from {fp} — skipped")
            continue
        dated.append((ts_utc, fp))

    # 4. Send them oldest first, so a failure leaves only older images stored
    provenance_id = run.provenance_id(client, variable, label)
    sent = 0
    for ts_utc, fp in sorted(dated):
        if not window.contains(ts_utc):
            continue
        result = client.ingest_image(
            das_name=img_cfg.das_name,
            tag=variable.tag if mode == "tagged" else None,
            signal_port_type=variable.signal_port_type,
            equipment_name=variable.equipment_name if mode == "tagless" else None,
            parameter_name=variable.parameter_name,
            unit_name=variable.destination_unit_name,
            timestamp=ts_utc.isoformat(),
            data_provenance_id=provenance_id,
            image_path=fp,
            signal_interface_name=img_cfg.signal_interface_name,
        )
        print(
            f"{label}: ingested {os.path.basename(fp)} -> "
            f"channel_id={result['channel_id']} value_image_id={result['value_image_id']}"
        )
        sent += 1

    if sent == 0:
        print(f"No new images for {label}")


def str_to_bool(s: str) -> bool:
    """Helper function to parse boolean flags received from the command line."""
    if s.lower() in {"y", "yes", "true"}:
        return True
    if s.lower() in {"n", "no", "false"}:
        return False
    raise ValueError(f"Argument value {s} is neither 'true' or 'false'")


def read_config_from_file(path: str) -> config.Config:
    """Load configuration settings from a YAML file into a Config object."""
    path_obj = Path(path)
    if not path_obj.is_file():
        raise ValueError(f"Could not find config file at {path}")
    with open(path_obj, encoding="utf-8") as f:
        file_config = yaml.safe_load(f)
    return config.Config(**file_config)


def read_configs_from_dir(dir_path: str) -> config.Config:
    """Merge all *.yaml files in dir_path into a single Config.

    api_config is taken from the first file that defines it.
    All list fields (file_configs, tsdb_configs, etc.) are concatenated.
    """
    path_obj = Path(dir_path)
    if not path_obj.is_dir():
        raise ValueError(f"Could not find config directory at {dir_path}")

    yaml_files = sorted(path_obj.glob("*.yaml"))
    if not yaml_files:
        raise ValueError(f"No *.yaml files found in {dir_path}")

    api_config_raw: dict | None = None
    merged: dict[str, list] = {
        "file_configs": [],
        "tsdb_configs": [],
        "scada_sql_configs": [],
        "vector_file_configs": [],
        "image_folder_configs": [],
        "matrix_file_configs": [],
    }

    for yaml_file in yaml_files:
        with open(yaml_file, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        if api_config_raw is None and "api_config" in data:
            api_config_raw = data["api_config"]
        for key in merged:
            merged[key].extend(data.get(key, []))

    if api_config_raw is None:
        raise ValueError(f"No api_config found in any *.yaml file in {dir_path}")

    return config.Config(api_config=api_config_raw, **merged)
