# Table Import

A utility that imports sensor, vector, and image data into the open_datEAUbase via its REST API.

## Installation

```bash
# from the importer/ directory
uv sync
```

## Usage

The entry point exposes three subcommands.

### import — ingest sensor data from a YAML config

```bash
uv run table-import import --config /path/to/config.yaml
uv run table-import import --config /path/to/config.yaml --dry-run
uv run table-import import --config /path/to/config.yaml --min-timestamp 2024-01-01T00:00:00
uv run table-import import --config /path/to/config.yaml \
    --reload-from 2024-03-01T00:00:00Z --reload-to 2024-03-08T00:00:00Z
```

`--dry-run` writes nothing: it only sends read requests to the API and does not open the data
files.  For each variable it prints the channel and the source it would load from, and warns about
each DAS, SignalInterface, Equipment, Channel or binning axis that a real import would create, so
a misspelled name shows up.  It stops with an error on a config the API would refuse: an unknown
parameter, unit or `signal_port_type`, equipment wired to another interface, or a channel or
binning axis stored with a different definition.

#### What a run loads

A run loads, for each variable, the rows later than the last row the API holds for its channel
(all rows for a new channel), and not before `min_timestamp`.  A time in `min_timestamp` without
an offset is read as UTC; one with an offset is converted.

Every time read from a source is converted to UTC in one place (`clock.py`) from the zone the
config names, whatever the clock of the machine running the importer.  `.tsdb` times are read as
UTC; the `timezone` field of `tsdb_structure` is not used.

- **Order.** Files are read oldest first, by the first time they hold (the name breaks ties).
  Rows are sent oldest first.  A file with no rows is skipped; a file that cannot be read fails
  its variable, and the rows after it are not sent, so the next run reads it again.
- **Time limit.** When `IMPORTER_MAX_SECONDS` has passed, the run stops reading, and sends only the
  rows earlier than the first time of the oldest file it has not read.  Run again, it carries on
  from there: runs cut short and repeated load the same rows as one run that is not cut short.
- **A variable that fails** (a missing folder, an unreadable file, a refused write) is reported
  with its reason, and the variables after it still run.  The command then exits with code 1.
  A config that does not validate stops the run before anything is loaded.
- **Blank readings** are not loaded.  A reading of 0 is a reading.
- **Conversion factor.** `conversion_factor` multiplies the values once, just before they are sent.
  Vector files do not use it.
- **Clock changes.** A wall-clock time can mean two instants when clocks go back, and none when they
  go forward.  Rows in the repeated hour are all kept: where the source's order steps back in
  time by more than a minute, the rows before the step are daylight time and the rows after it
  standard time; otherwise, if each repeated time occurs twice, the first is daylight time and the
  second standard time; otherwise the rows are standard time (daylight time while the file is
  still being written).  A file or query that holds only one pass through the hour, in no
  particular order, can be read an hour off.  A time in the skipped hour is read with the
  standard offset.  Text files drop lines they cannot parse (`on_bad_lines="skip"`).

#### Loading a period again

`--reload-from` and `--reload-to` load a period again whatever the API already holds.  Each
takes an ISO 8601 time with its offset (`Z` or `+hh:mm`); a time without one is refused.  The
period is from `--reload-from` included to `--reload-to` excluded; either may be left out.
`min_timestamp` still applies as a floor, and the time limit does not.

- Rows the API already holds for a channel and time are **kept as they are**, not replaced; a
  reload fills gaps and does not correct values already stored.  Run it twice and the second run
  changes nothing.
- The API skips numeric and vector rows it already holds, and keeps the stored row of an image
  already held at that time.

### paths — list what a config names

```bash
uv run table-import paths --config /path/to/config.yaml
```

Prints, as JSON, the data files and folders and the credentials files the config names. The Windows
deploy uses it to let the importer's account read them.

### l5x — load a Logix5000 L5X export

```bash
uv run table-import l5x FILE.L5X --signal-interface <name> [--das-name <name>] [--dry-run]
```

Parses an Allen-Bradley L5X archive, creates the SignalInterface + ports + channels in the
database, and opens ChannelPortHistory rows.  `--dry-run` prints the planned creates without
writing anything.

Example:

```bash
uv run table-import l5x modelEAU_Hedi_Latest260323.L5X \
    --signal-interface hedi_plc \
    --dry-run
```

## YAML configuration

### Root structure

```yaml
api_config:
  api_url: http://localhost:8000/api/v1
  min_timestamp: "2024-01-01T00:00:00"   # optional global cutoff

file_configs: [...]            # tagged or tagless CSV/text files
tsdb_configs: [...]            # WTW TSDB binary files
scada_sql_configs: [...]       # PilEAUte SCADA SQLite/SQL Server (ODBC Driver 18; scada_structure.odbc_driver names another)
vector_file_configs: [...]     # spectrophotometry / distribution files
image_folder_configs: [...]    # inline camera image folders
```

A SCADA source on SQL Server connects encrypted and verifies the server's certificate.
Two fields of its `scada_structure` relax that for one server:

```yaml
scada_structure:
  trust_server_certificate: true   # accept a self-signed certificate
  encrypt: false                   # for a server too old for TLS 1.2: data travels in clear
```

### Signal Interface field

`signal_interface_name` sits at the root of every source-level config (under `file_configs`,
`tsdb_configs`, etc.), alongside `das_name`. It names the SignalInterface the data comes
through (one probe bus, one PLC, one controller, one instrument link):

```yaml
file_configs:
- name: my_sensor
  mode: tagless
  das_name: my_das           # DataAcquisitionSystem — the software/hardware that logs data
  signal_interface_name: my_si  # SignalInterface — the physical instrument bus or port
  ...
```

- **Tagless** sources (`mode: tagless`) must set it: it is the identity of the connection
  point, and the equipment is wired to it.
- **Tagged** sources should set it: the interface then carries every tag of the source,
  one Channel per tag (a PLC with 7 tags is one interface with 7 channels). If omitted,
  each tag becomes its own interface.
- The SignalInterface is created under the DAS on first use. An equipment can be wired to
  only one interface at a time; ingesting it under a different one is rejected (409) until
  the rewire is recorded explicitly.

### Per-variable fields (common)

| Field | Type | Description |
| --- | --- | --- |
| `name` | str | Unique label for this variable in logs |
| `parameter_name` | str | Must match a `Parameter` row in the database |
| `source_unit_name` | str | Unit label of the raw source data (documentation only) |
| `destination_unit_name` | str | Must match a `Unit` row in the database |
| `directory_path` | str | Path to the folder containing data files |
| `tag` | str | TagName used to resolve/create the Channel (tagged mode) |
| `equipment_name` | str | Equipment Identifier (tagless mode) |
| `signal_port_type` | str | `value` (default), `status`, `alarm`, or `uncertainty` |
| `conversion_factor` | float | Multiply raw values before ingest (default 1.0) |

## Example configs

Examples are provided under [configs/examples/](configs/examples/):

| File | DAS | Signal Interface | Pattern |
| --- | --- | --- | --- |
| `monEAU_iqsensor.yaml` | `monEAU_box` | `iqsensor_net_bus` | IQSensor Net digital bus, one SI per bus |
| `sc1000_via_plc.yaml` | `pilEAUTE_SCADA` | `pilEAUTE_PLC` | Hach SC1000 read through a PLC via the SCADA database |
| `logix5000_direct.yaml` | `hedi_plc` | `hedi_plc` | PLC is the interface; DAS == SI name |
| `spectrolyser_basestation.yaml` | `basestation` | (inferred) | Tagged vector file, no explicit interface |

Validate any example against a running database:

```bash
uv run table-import import --config configs/examples/monEAU_iqsensor.yaml --dry-run
```
