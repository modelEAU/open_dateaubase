# Inserting Data: Step-by-Step Walkthroughs

This page explains how to add measurement data to open_datEAUbase for each value type
the schema supports. It is written for practitioners who already understand the domain
but are new to the schema.

---

## The central idea: Channel as a stream descriptor

Every sensor measurement series is described by **one row in `dbo.Channel`**.
That row is not a measurement — it identifies the invariant *stream*: which tag on which
signal interface carries which parameter, with what provenance and in what unit.

The `ValueKind_ID` column on the Channel row determines which storage table holds the
actual values:

| ValueKind_ID | Name | Storage table | When to use |
| --- | --- | --- | --- |
| 1 | Scalar | `dbo.Value` | One number per timestamp (pH, TSS, temperature, …) |
| 2 | Vector | `dbo.ValueVector` | A 1-D distribution over a physical axis (spectrum, PSD, …) |
| 3 | Matrix | `dbo.ValueMatrix` | A 2-D joint distribution over two physical axes (size × velocity, …) |
| 4 | Image | `dbo.ValueImage` | A camera or microscope frame stored as a file reference |

A Channel row is created **automatically on first ingest** via the self-configuring
find-or-create pattern — no manual setup required. See
[Self-Configuring Ingestion](../architecture/ingestion_routing.md) for details.

Lab measurements (discrete sample results) do **not** use the Channel model.
See [Lab Data](../architecture/lab_data.md).

---

## Prerequisites (all types)

Before inserting any values, the following lookup rows must exist. Most are set up once
per deployment and reused across many series.

| Table | What it holds | Example |
| --- | --- | --- |
| `dbo.Watershed` | Drainage area | "Rivière Saint-Charles" |
| `dbo.Site` | Physical installation site | "WWTP Est Inlet" |
| `dbo.SamplingPoints` | Specific measurement location at a site | "WWTP-IN-01" |
| `dbo.Parameter` | The quantity being measured | "TSS", "Absorbance" |
| `dbo.Unit` | Measurement unit | "mg/L", "nm", "m/s" |
| `dbo.EquipmentModel` | Instrument make/model | "ISCO 6712 autosampler" |
| `dbo.Equipment` | Specific instrument serial number | "ISCO-001" |
| `dbo.Person` | Person responsible for data | "M. Tremblay" |
| `dbo.DataProvenance` | How data was produced | Sensor (1), Lab (2), Manual (3) |

These are populated with plain `INSERT` statements and are independent of value type.
The `EquipmentInstallation` table is also populated to record where the equipment is
physically deployed (see [Sensor Lifecycle](../architecture/sensor_lifecycle.md)).

---

## Walk-through 1 — Scalar data from a sensor (via API)

**Scenario:** A TSS probe at WWTP-IN-01 reports one mg/L reading every 15 minutes.

### Using the API (recommended)

```bash
POST /api/v1/ingest/sensor
```

```json
{
  "das_name": "PlantSCADA",
  "signal_interface_name": "PlantPLC",
  "tag": "TIT-101",
  "parameter_name": "TSS",
  "unit_name": "mg/L",
  "values": [
    {"timestamp": "2025-09-10T10:00:00Z", "value": 185.0},
    {"timestamp": "2025-09-10T10:15:00Z", "value": 192.3},
    {"timestamp": "2025-09-10T10:30:00Z", "value": 178.9}
  ]
}
```

Response includes the `channel_id` that was found or created, and `rows_written`.

On first call for this `(signal_interface_name, tag, parameter_name,
data_provenance_kind_id)` combination, a new `Channel` row is created automatically. All
subsequent calls for the same stream reuse that `Channel_ID`. `signal_interface_name` is
required: it names the PLC, basestation or controller that carries the tag.

### Retrieve the data

```sql
SELECT v.[Value], o.[Timestamp]
FROM   [dbo].[Value] v
JOIN   [dbo].[Observation] o ON v.[Observation_ID] = o.[Observation_ID]
WHERE  o.[Channel_ID] = 1  -- the channel_id returned by the ingest call
ORDER BY o.[Timestamp];
```

---

## Walk-through 2 — Spectrum data from a UV-Vis spectrometer

**Scenario:** A S::CAN spectro::lyser at WWTP-IN-01 measures UV-Vis absorbance
across wavelengths 200–750 nm, sampled into 7 wavelength bands.
It produces one full spectrum every 15 minutes.

The key difference from Scalar: you have **an ordered set of values per timestamp**,
each associated with a specific wavelength band. The schema stores this using:

- `ValueBinningAxis` — defines the physical axis (name and unit)
- `ValueBin` — defines each band: a `[LowerBound, UpperBound)` half-open interval
- `ChannelAxis` — links the Channel series to its axis (1 row for Vector)
- `ValueVector` — stores the actual values (one row per bin per timestamp)

### Step 1: Create the binning axis

A platform administrator creates the axis once; its `unit_id` must reference an existing unit.

```bash
POST /api/v1/value-binning-axes
```

```json
{
  "name": "UV-Vis 200-750nm",
  "description": "S::CAN spectro::lyser wavelength axis",
  "unit_id": 6,
  "bin_kind": "interval",
  "bins": [
    {"bin_index": 0, "lower_bound": 200, "upper_bound": 300},
    {"bin_index": 1, "lower_bound": 300, "upper_bound": 400}
  ]
}
```

List one entry per band (seven here). The response carries the `binning_axis_id`.

### Step 2: Ingest the spectra

```bash
POST /api/v1/ingest/sensor-vector
```

```json
{
  "das_name": "PlantSCADA",
  "signal_interface_name": "SpectrolyserBasestation",
  "tag": "spectrolyser",
  "parameter_name": "Absorbance spectrum",
  "unit_name": "m-1",
  "binning_axis_id": 1,
  "observations": [
    {"timestamp": "2025-09-10T10:00:00Z", "bin_values": [0.12, 0.18, 0.25, 0.31, 0.22, 0.15, 0.09]}
  ]
}
```

`bin_values` must have one entry per bin of the axis. The API creates the `Channel`, links
the axis and writes one `ValueVector` row per bin. Direct-connect instruments use
`/ingest/sensor-vector-tagless` with `equipment_name` in place of `tag`.

### Retrieve a spectrum

```sql
SELECT
    vb.[BinIndex],
    (vb.[LowerBound] + vb.[UpperBound]) / 2.0  AS wavelength_nm,
    vv.[Value]                                  AS absorbance
FROM   [dbo].[ValueVector] vv
JOIN   [dbo].[Observation] o  ON vv.[Observation_ID] = o.[Observation_ID]
JOIN   [dbo].[ValueBin]    vb ON vv.[ValueBin_ID]    = vb.[ValueBin_ID]
WHERE  o.[Channel_ID] = 1  -- the channel_id returned by the ingest call
  AND  o.[Timestamp]  = '2025-09-10T10:00:00.0000000'
ORDER BY vb.[BinIndex];
```

---

## Walk-through 3 — Image data from a camera or microscope

**Scenario:** A camera captures JPEG images at the start of each rain event. Images are
stored in object storage; the database stores frame metadata and a pointer to the file.

```bash
POST /api/v1/ingest/sensor-image   (multipart/form-data)
```

Form fields: `das_name`, `signal_interface_name`, `tag` (or `equipment_name` for a
direct-connect device), `parameter_name`, `unit_name`, `timestamp` (ISO 8601) and the
`image` file. The API stores the file, creates the `Channel` and writes the `ValueImage`
metadata row.

---

## Walk-through 4 — 2-D Matrix (particle size × settling velocity)

**Scenario:** A LISST-Portable|Xr measures a joint particle size × settling velocity
distribution. Each measurement is a 2-D grid: 4 size classes × 2 velocity classes.

Create the two binning axes as in Walk-through 2 (`POST /api/v1/value-binning-axes`),
then ingest the grids:

```bash
POST /api/v1/ingest/sensor-matrix
```

```json
{
  "das_name": "PlantSCADA",
  "signal_interface_name": "LisstController",
  "tag": "lisst",
  "parameter_name": "Particle size-velocity distribution",
  "unit_name": "%",
  "row_axis_id": 2,
  "col_axis_id": 3,
  "observations": [
    {
      "timestamp": "2025-09-10T10:00:00Z",
      "matrix": [[1.0, 2.0], [3.0, 4.0], [5.0, 6.0], [7.0, 8.0]]
    }
  ]
}
```

`matrix[row][col]` follows the axes: rows by `row_axis_id`, columns by `col_axis_id`
(the two must differ). The API links both axes to the `Channel` and writes the
`ValueMatrix` cells. Direct-connect instruments use `/ingest/sensor-matrix-tagless`.

---

## Summary

| Value type | ChannelAxis rows | Storage table | Rows per timestamp |
| --- | --- | --- | --- |
| Scalar | 0 | `dbo.Value` | 1 |
| Vector | 1 (`AxisRole = 0`) | `dbo.ValueVector` | n_bins |
| Matrix | 2 (`AxisRole = 0` and `1`) | `dbo.ValueMatrix` | n_row_bins × n_col_bins |
| Image | 0 | `dbo.ValueImage` | 1 (one frame) |

`Channel.ValueKind_ID` is the single discriminator that drives which table to query.

To list all Vector channels:

```sql
SELECT c.[Channel_ID], p.[Parameter]
FROM   [dbo].[Channel]    c
JOIN   [dbo].[ValueKind]  vk ON c.[ValueKind_ID] = vk.[ValueKind_ID]
JOIN   [dbo].[Parameter]  p  ON c.[Parameter_ID] = p.[Parameter_ID]
WHERE  vk.[Name] = 'Vector';
```
