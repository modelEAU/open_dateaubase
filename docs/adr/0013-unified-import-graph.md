# Unified import graph for sensor files and lab sheets

Date: 2026-12-24

## Status

Accepted

## Context

Ingestion into `open_dateaubase` is currently split across two independent
engines:

1. **Interactive sheet importer (`app/components/import_engine/`):** A portable
   transform-DAG engine (`dag.py`, `formula.py`, `builders.py`, `sync.py`)
   backed by `ImportRecipe` records in the database for lab sheets, sensor
   CSVs, events, and calibrations.
2. **Scheduled unattended importer (`importer/src/table_import/`):** Separate
   hand-written readers (`data_file.py`, `tsdb_file.py`,
   `pilEAUte_scada_source.py`, image-folder scanning) driven by local YAML
   configuration files (`importer/configs/*.yaml`).

Maintaining two engines creates concrete problems:

- Parsing fixes (such as DST fall-back repeated-hour disambiguation or European
  decimal parsing) have to be implemented and verified twice and routinely
  drift.
- The YAML importer parses multi-channel files (such as s::can `.par` files)
  once per parameter instead of reading once and fanning out.
- Legacy YAML configs hardcode numeric quality-code IDs and silently
  auto-create missing infrastructure (`DataAcquisitionSystem`,
  `SignalInterface`, `Equipment`) on typos, creating ghost entities and
  splitting time series.
- Unattended runs have no database-tracked versioned recipe provenance, no
  bad-row failure threshold, and no shared preview UI in the app.

A parity check against all five tracked YAML configurations
(`wwtp_rodtox.yaml`, `wwtp_scan_anaprolyser.yaml`, `wwtp_plc_scada.yaml`,
`wwtp_basestation.yaml`, and `wwtp_microscope.yaml`) confirmed that the graph
engine reproduces identical timestamps and values across scalar CSV/TSV,
multi-channel `.par`, 221-bin UV-Vis `.fp` spectra, SQL historian tags, WTW
`.tsdb` binaries, and microscope image folders once the connectors, fan-out
branches, and vector/image output sinks are present.

## Decision

**Unify interactive and unattended ingestion onto one `connector -> steps ->
outputs` import graph engine housed in `open_dateaubase.import_engine`, extend
`ImportRecipe` with immutable versions and `ScheduledImportSource` bindings,
and retire the legacy YAML readers after parity-verified cutover.**

### 1. Shared engine location (`open_dateaubase.import_engine`)

Move `app/components/import_engine/` (`dag.py`, `formula.py`, `builders.py`,
`sync.py`) together with the monotonic repeated-hour UTC clock conversion
(`clock.py`) into `src/open_dateaubase/import_engine/`.

- `pandas` and `openpyxl` live behind an optional `[ingest]` extra of
  `open_dateaubase` so `open_dateaubase.client` remains thin and dependency-free
  for lightweight scripts.
- Both `app/` and `importer/` import from `open_dateaubase.import_engine`,
  avoiding any dependency from the headless scheduled importer on Streamlit or
  `app/`.
- Moving `clock.py`'s monotonic repeated-hour disambiguation into the shared
  `parse_datetime` step guarantees that interactive and unattended runs handle
  both spring-forward and fall-back DST transitions identically.

### 2. Portable `ImportRecipe` graphs, immutable versions, and scheduled sources

- **Portable graph (`ImportRecipe`, `SchemaVersion: "2.0"`):** Extend
  `ImportRecipe` to store the full portable graph (`connector` kind + format
  params, `steps` DAG with `from:` fan-out, and `outputs`). Recipes use
  **names only** — never org-local numeric database IDs, local filesystem
  paths, or credentials — so they remain safely shareable across organizations
  (`private`, `org`, `shared_orgs`, `public_template`).
- **Immutable versions (`ImportRecipeVersion`):** Editing a recipe always
  writes a new version (`VersionNumber = 1, 2, ...`) without mutating earlier
  versions. Every `ImportRun` records `(ImportRecipe_ID, VersionNumber)` and a
  SHA-256 digest of the executed graph JSON, ensuring full scientific
  provenance and one-click rollback to any prior version.
- **Scheduled sources (`ScheduledImportSource`):** Unattended runs are
  configured via an org-owned `ScheduledImportSource` record (not tied to a
  single campaign, since one SCADA or online analyser often feeds many
  campaigns) linking:
  - `ImportRecipe_ID` + pinned `VersionNumber` (or `latest`),
  - `ConnectionName` (an opaque name resolved on the plant host to a local
    directory, ODBC DSN, SQLite path, or credentials),
  - `Bindings` (mapping each graph output port to named `DataAcquisitionSystem`,
    `SignalInterface`, `Tag`/`Equipment`, `Parameter`, `Unit`, and
    `DataProvenance`),
  - `Schedule` (cron/interval, enabled flag, bad-row threshold, and late-data
    lookback window),
  - `Authority` (`app` or `yaml`), enforcing one authoritative configuration
    source per scheduled stream.

### 3. Error handling and bad-row thresholds

During an unattended run, valid rows are staged and every unreadable row is
recorded in the run report with source/file, row index, raw excerpt, and reason
(capped at a bounded sample such as 200 detailed errors plus the total bad-row
count).

If the bad-row fraction exceeds the source's configured threshold (default
`5%`, configurable `0%`-`100%`), the run **aborts before committing the batch**
and reports failure. Isolated corrupted logger lines do not halt overnight
telemetry, while schema drift or firmware format changes (which fail most or
all rows) fail loudly instead of silently reporting zero new rows.

### 4. Strict name-only lookup (no auto-creation)

Unattended runs **never** auto-create `DataAcquisitionSystem`,
`SignalInterface`, `SignalPort`, `Equipment`, `Parameter`, `Unit`, or
`QualityCode` records. Before storing any measurements, the runner resolves all
referenced names against existing entities; if any name is unknown (for example
a typo or stray whitespace in an interface name), the run refuses immediately
and reports every unknown entity alongside valid candidates. Infrastructure is
created explicitly in the app or setup wizard.

### 5. Resume watermark per output channel

"How far an import got" continues to be derived from stored observations via
`max(Timestamp)` per output channel, rather than a separate file-cursor table:

- Reading the high-water mark from `Observation` is self-healing across
  restarts, partial multi-channel commits, reloads, deletes, and time-bounded
  runs (`IMPORTER_MAX_SECONDS`).
- File-folder connectors sort candidate files oldest-first by their first
  readable timestamp so interrupted runs resume cleanly on the next invocation.
- Late-arriving data is covered by an optional per-source lookback window and
  explicit `--reload-from` / `--reload-to` overrides.

### 6. One-time YAML migration and retirement of legacy readers

An idempotent CLI command (`table-import migrate-yaml`) translates each legacy
YAML config into a portable `SchemaVersion: "2.0"` graph JSON (and optionally
registers it through the API). The five tracked configurations run side-by-side
until parity passes across all test scenarios (normal runs, interrupted runs,
repeated runs, spring-forward and fall-back DST, and named status mapping),
after which the legacy readers (`data_file.py`, `tsdb_file.py`,
`pilEAUte_scada_source.py`) and YAML config loader are deleted. Graphs remain
exportable and importable as clean JSON/YAML files (names only, no DB IDs or
secrets) for Git versioning and sharing.

## The five tracked configurations as portable graphs

Every graph below uses **names only** (zero database IDs) and delegates
host-local paths and credentials to a named host `connection`.

### 1. `wwtp_rodtox` (two subdirectories -> two scalar channels)

One parameterized portable recipe (`rodtox_semicolon_csv`) serves both
scheduled bindings:

```yaml
recipe: rodtox_semicolon_csv
schema_version: "2.0"
connector:
  kind: delimited_folder
  params:
    extension: ".csv"
    separator: ";"
    encoding: "utf-8"
    drop_null_bytes: true
steps:
  - id: block
    op: select_block
    params: { header_row: 1, data_start_row: 2, drop_trailing_rows: 1 }
  - id: keep_var
    op: filter_rows
    from: block
    params: { include_equals: { VarName: "${source_variable_name}" } }
  - id: ts
    op: parse_datetime
    from: keep_var
    params: { column: TimeString, target: timestamp, tz: "America/Montreal", fmt: "%d.%m.%Y %H:%M:%S" }
  - id: val
    op: parse_number
    from: ts
    params: { column: VarValue, target: value, decimal: "," }
outputs:
  - id: out_scalar
    kind: sensor_scalar
    from: val
    columns: { timestamp: timestamp, value: value }
    defaults: { provenance: "Sensor" }
```

Scheduled bindings (resolved on the host):

1. `connection: rodtox_temp_dir` -> `source_variable_name: HMI_Temp` -> DAS
   `TEST_monEAU`, Interface `TEST_rodtox-SI-01`, Equipment `TEST_Rodtox-001`,
   Parameter `Temperature`, Unit `°C`.
2. `connection: rodtox_do_dir` -> `source_variable_name: HMI_DO` -> DAS
   `TEST_monEAU`, Interface `TEST_rodtox-SI-01`, Equipment `TEST_Rodtox-001`,
   Parameter `Dissolved oxygen concentration`, Unit `mg/L`.

### 2. `wwtp_scan_anaprolyser` (`.par` four-channel fan-out + `.fp` UV-Vis vector)

**2a. `.par` scalar parameters (read once, fanned out to four outputs;
`column_prefix` tolerates range changes in header names):**

```yaml
recipe: scan_anapro_par
schema_version: "2.0"
connector:
  kind: delimited_folder
  params: { extension: ".par", separator: "\t", encoding: "iso-8859-1" }
steps:
  - id: block
    op: select_block
    params: { header_row: 2, data_start_row: 3 }
  - id: ts
    op: parse_datetime
    from: block
    params: { column: "Date/Time", target: timestamp, tz: "America/Montreal", fmt: "%Y.%m.%d  %H:%M:%S" }
  - id: qc
    op: conditional_map
    from: ts
    params:
      column: Status
      target: quality_code
      mapping: { OK: null, Warning: "Suspect" }
      default: "Suspect"
  - id: tss_val
    op: parse_number
    from: qc
    params: { column_prefix: "TSSeq [mg/l]", target: value, decimal: "," }
  - id: cod_val
    op: parse_number
    from: qc
    params: { column_prefix: "CODeq [mg/l]", target: value, decimal: "," }
  - id: nh4_val
    op: parse_number
    from: qc
    params: { column_prefix: "NH4-N [mg/L]", target: value, decimal: "," }
  - id: temp_val
    op: parse_number
    from: qc
    params: { column_prefix: "Temp. [°C]", target: value, decimal: "," }
outputs:
  - id: scan_tss
    kind: sensor_scalar
    from: tss_val
    columns: { timestamp: timestamp, value: value, quality_code: quality_code }
    binding: { parameter: "TSS concentration", unit: "mg/L", provenance: "Sensor" }
  - id: scan_cod
    kind: sensor_scalar
    from: cod_val
    columns: { timestamp: timestamp, value: value, quality_code: quality_code }
    binding: { parameter: "COD concentration", unit: "mg/L", provenance: "Sensor" }
  - id: scan_nh4n
    kind: sensor_scalar
    from: nh4_val
    columns: { timestamp: timestamp, value: value, quality_code: quality_code }
    binding: { parameter: "Ammonium-N concentration", unit: "mg/L", provenance: "Sensor" }
  - id: scan_temp
    kind: sensor_scalar
    from: temp_val
    columns: { timestamp: timestamp, value: value, quality_code: quality_code }
    binding: { parameter: "Temperature", unit: "°C", provenance: "Sensor" }
```

**2b. `.fp` UV-Vis absorbance spectrum (221 wavelength bins, 200.0-750.0 nm,
step 2.5 nm):**

```yaml
recipe: scan_anapro_fp_uvvis
schema_version: "2.0"
connector:
  kind: delimited_folder
  params: { extension: ".fp", separator: "\t", encoding: "iso-8859-1" }
steps:
  - id: block
    op: select_block
    params: { header_row: 3, data_start_row: 4 }
  - id: ts
    op: parse_datetime
    from: block
    params: { column: "Date/Time", target: timestamp, tz: "America/Montreal", fmt: "%Y.%m.%d  %H:%M:%S" }
  - id: qc
    op: conditional_map
    from: ts
    params:
      column: Status_0
      target: quality_code
      mapping: { OK: null, Warning: "Suspect" }
      default: "Suspect"
outputs:
  - id: scan_absorbance
    kind: sensor_vector
    from: qc
    columns: { timestamp: timestamp, quality_code: quality_code }
    axis:
      name: "UV-Vis 200-750 nm (2.5 nm)"
      unit: "nm"
      bin_mode: nominal
      column_pattern: { start: 200.0, stop: 750.0, step: 2.5, format: "{:.2f}" }
    binding: { parameter: "UV-Vis absorbance", unit: "Abs/m", provenance: "Sensor" }
```

### 3. `wwtp_plc_scada` (SQL historian -> seven tagged scalar channels)

```yaml
recipe: pileaute_scada_historian
schema_version: "2.0"
connector:
  kind: scada_sql
  params:
    connection: pileaute_scada_db   # SQLite path or ODBC DSN/credentials resolved on host
    float_table: FloatTable_hedi
    tag_table: TagTable
    tags: [HMI_pH, HMI_Cond, HMI_Temp, HMI_Flow, HMI_Level, HMI_Turb, HMI_DO]
steps:
  - id: ts
    op: parse_datetime
    params: { column: timestamp_text, target: timestamp, tz: "America/Montreal" }
  - id: val
    op: parse_number
    from: ts
    params: { column: Val, target: value }
outputs:
  - id: plc_ph
    kind: sensor_scalar
    from: val
    filter: { tag: HMI_pH }
    binding: { tag: HMI_pH, parameter: "pH", unit: "pH units", provenance: "Sensor" }
  - id: plc_conductivity
    kind: sensor_scalar
    from: val
    filter: { tag: HMI_Cond }
    binding: { tag: HMI_Cond, parameter: "Conductivity", unit: "mS/cm", provenance: "Sensor" }
  - id: plc_temperature
    kind: sensor_scalar
    from: val
    filter: { tag: HMI_Temp }
    binding: { tag: HMI_Temp, parameter: "Temperature", unit: "°C", provenance: "Sensor" }
  - id: plc_flow
    kind: sensor_scalar
    from: val
    filter: { tag: HMI_Flow }
    binding: { tag: HMI_Flow, parameter: "Flow", unit: "m³/h", provenance: "Sensor" }
  - id: plc_level
    kind: sensor_scalar
    from: val
    filter: { tag: HMI_Level }
    binding: { tag: HMI_Level, parameter: "Level", unit: "m", provenance: "Sensor" }
  - id: plc_turbidity
    kind: sensor_scalar
    from: val
    filter: { tag: HMI_Turb }
    binding: { tag: HMI_Turb, parameter: "Turbidity", unit: "NTU", provenance: "Sensor" }
  - id: plc_do
    kind: sensor_scalar
    from: val
    filter: { tag: HMI_DO }
    binding: { tag: HMI_DO, parameter: "Dissolved oxygen concentration", unit: "mg/L", provenance: "Sensor" }
```

### 4. `wwtp_basestation` (WTW `.tsdb` binary -> one scalar channel)

```yaml
recipe: wtw_tsdb_binary
schema_version: "2.0"
connector:
  kind: wtw_tsdb_folder
  params:
    connection: basestation_dir
    extension: ".tsdb"
    drop_pre_epoch_ticks: true
steps:
  - id: ts
    op: parse_datetime
    params:
      column: raw_time
      target: timestamp
      tz: "UTC"   # set to device clock basis (UTC or local timezone) per deployment
outputs:
  - id: basestation_turbidity
    kind: sensor_scalar
    from: ts
    columns: { timestamp: timestamp, value: value }
    binding:
      das: TEST_monEAU
      signal_interface: TEST_monEAU-basestation-SI-01
      equipment: TEST_Basestation-Turb
      parameter: "Turbidity"
      unit: "NTU"
      provenance: "Sensor"
```

### 5. `wwtp_microscope` (image folder -> one image channel)

```yaml
recipe: microscope_image_folder
schema_version: "2.0"
connector:
  kind: image_folder
  params:
    connection: microscope_floc_dir
    extensions: [".jpg", ".jpeg", ".png", ".tiff"]
    timestamp_source: mtime
    timezone: "America/Montreal"
steps: []   # connector emits (file_path, timestamp_utc, sha256) rows directly
outputs:
  - id: microscope_floc_morphology
    kind: sensor_image
    columns: { timestamp: timestamp_utc, file_path: file_path }
    binding:
      das: TEST_student_PC
      signal_interface: TEST_microscope-SI-01
      equipment: TEST_microscope_001
      parameter: "floc_morphology"
      unit: "-"
      provenance: "Sensor"
```

## Incremental build plan (five slices)

The migration is cut into five vertical slices so the existing scheduled
importer stays operational at every step until final cutover:

1. **Extract shared engine (`src/open_dateaubase/import_engine/`):** Move
   `dag.py`, `formula.py`, `builders.py`, `sync.py`, and `clock.py`; add DAG
   branch/fan-out (`from:`) support and unit tests. Existing importer stays
   untouched.
2. **Connectors and new output sinks:** Implement `delimited_folder`,
   `wtw_tsdb_folder`, `scada_sql`, and `image_folder` connectors plus
   `sensor_vector` and `sensor_image` output builders; prove parity on all five
   tracked configurations across normal, interrupted, repeated, and both DST
   transition scenarios (including named status-code coverage). Existing
   importer remains untouched.
3. **Recipe versioning and scheduled-source schema:** Add `ImportRecipeVersion`,
   `ScheduledImportSource`, and `ImportRun` (with lease locking, strict
   name-only lookup, bad-row threshold enforcement, and the
   `table-import migrate-yaml` CLI).
4. **App preview and setup wizard:** Reuse the import workbench UI for sensor
   sources to preview connector output and transform steps, bind channels,
   configure schedules, and inspect run reports.
5. **Cutover and legacy removal:** Switch the five tracked configurations to
   graph mode, verify live-run parity, and delete legacy `data_file.py`,
   `tsdb_file.py`, `pilEAUte_scada_source.py`, and the legacy YAML config
   loader.

## Consequences

- One ingestion engine serves both interactive lab/sensor uploads and
  unattended plant telemetry, eliminating duplicate parsing and timezone bugs.
- Multi-channel files (such as `.par`) are read once and fanned out across
  output ports.
- Every automated import run is traceable to an immutable recipe version and
  graph SHA-256 digest.
- Strict name-only lookup catches configuration typos immediately instead of
  creating ghost equipment or interfaces; existing configs with typos (such as
  leading whitespace in interface names) must be corrected during migration.
- `open_dateaubase` gains an optional `[ingest]` extra while its core API
  client keeps zero heavy data dependencies.

## Alternatives rejected

- **Import directly from `app/components/import_engine/` inside `importer/`:**
  Couples the headless scheduled importer to the Streamlit UI package.
- **Keep both engines indefinitely (YAML for sensors, graphs for sheets):**
  Guarantees ongoing bug drift across datetime parsing, decimal handling,
  status mapping, and censoring rules.
- **Mutate `ImportRecipe` in place without version history:** Destroys
  provenance for historical runs and makes rolling back a broken edit manual
  and error-prone.
- **Store a separate file-cursor watermark table:** Diverges from actual stored
  data whenever rows are reloaded, deleted, or partially committed across
  multiple channels in one file.
- **Continue auto-creating missing infrastructure during unattended runs:**
  Turns every typo into permanent duplicate infrastructure and fragmented time
  series.
