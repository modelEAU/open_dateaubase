# Lab result supersession chains and sensor quality history

Date: 2026-12-24

## Status

Accepted

## Context

Laboratory measurements occasionally require correction after they have been
saved — for example fixing a decimal-point transcription error, applying a
missed blank subtraction, replacing a misfiled microscopy image, or withdrawing
a measurement entered against the wrong sample. Scientific traceability requires
that earlier versions remain visible (rendered struck through) with **who**
changed them, **when**, and **why**, while default charts, exports, and
calculations use only the current value.

Separately, operators routinely update sensor `QualityCode` flags in bulk (for
example marking 10,000 timestamps `Suspect` after discovering probe fouling).

Today the schema cannot express either workflow cleanly:

- `LabAnalysis` has an unconditional unique constraint
  `UQ_LabAnalysis_Identity (LabExperiment_ID, AnalysisSeries_ID, Sample_ID,
  Replicate)`, so a replacement row cannot coexist with the original row.
- Lab measurements are polymorphic across four payload tables (`Value`,
  `ValueVector`, `ValueMatrix`, `ValueImage`) linked through `Observation`.
- Overwriting a row in place destroys prior values and makes `ReviewStatus =
  Approved` misleading if a previously approved number is modified.
- Deleting a mistaken row silently erases audit history.

## Decision

**Keep earlier lab versions in `LabAnalysis` as an append-only linear
supersession chain enforced by filtered unique indexes, and record sensor
quality-code edits in a dedicated append-only `ObservationQualityHistory`
table.**

### 1. In-place supersession chain on `LabAnalysis`

Four nullable columns are added to `LabAnalysis`:

- `SupersededBy_ID` (`int NULL`, FK -> `LabAnalysis.LabAnalysis_ID`) — points to
  the replacement row; `NULL` when the row is current or withdrawn.
- `SupersededAt` (`datetime2(7) NULL` on SQL Server / `timestamptz NULL` on
  PostgreSQL) — UTC timestamp of supersession or withdrawal; `NULL` if and only
  if the row is current.
- `SupersededByPerson_ID` (`int NULL`, FK -> `Person.Person_ID`) — person who
  performed the correction or withdrawal.
- `SupersededReason` (`nvarchar(500) NULL` / `varchar(500) NULL`) — mandatory
  non-blank reason whenever the row is superseded or withdrawn.

Database invariants enforced on both SQL Server and PostgreSQL:

- **One current result per identity:** Replace the unconditional
  `UQ_LabAnalysis_Identity` constraint with a filtered unique index:

  ```sql
  -- SQL Server
  CREATE UNIQUE INDEX UQ_LabAnalysis_CurrentIdentity
      ON dbo.LabAnalysis (LabExperiment_ID, AnalysisSeries_ID, Sample_ID, Replicate)
      WHERE SupersededAt IS NULL;

  -- PostgreSQL
  CREATE UNIQUE INDEX "UQ_LabAnalysis_CurrentIdentity"
      ON dbo."LabAnalysis" ("LabExperiment_ID", "AnalysisSeries_ID", "Sample_ID", "Replicate")
      WHERE "SupersededAt" IS NULL;
  ```

- **State consistency (`CK_LabAnalysis_SupersessionState`):** Either all four
  columns (`SupersededAt`, `SupersededByPerson_ID`, `SupersededReason`,
  `SupersededBy_ID`) are `NULL` (current row), or `SupersededAt`,
  `SupersededByPerson_ID`, and `SupersededReason` are all `NOT NULL` with
  non-blank `SupersededReason` (superseded or withdrawn row).
- **No self-supersession (`CK_LabAnalysis_NoSelfSupersede`):**
  `SupersededBy_ID IS NULL OR SupersededBy_ID <> LabAnalysis_ID`.
- **Linear version chain (`UQ_LabAnalysis_SupersededBy`):** A filtered unique
  index on `(SupersededBy_ID) WHERE SupersededBy_ID IS NOT NULL` guarantees a
  strictly linear chain (`v1 -> v2 -> v3`) rather than a branching tree.
- **Organization boundary:** A composite/same-organization foreign key ensures
  `SupersededBy_ID` belongs to the same `OrgId` as the superseded row,
  preserving tenant isolation from
  [ADR-0008](0008-org-tenancy-row-level-security.md).

Default reads across charts, exports, calculations, and API endpoints filter to
`WHERE la.SupersededAt IS NULL` (`include_superseded=false`). Passing
`include_superseded=true` returns the full version chain so the UI can display
prior versions struck through with author, timestamp, and reason.

### 2. Coverage across lab payload types

Scalar (`Value`), spectral (`ValueVector`), matrix (`ValueMatrix`), and image
(`ValueImage`) lab results all share the `LabAnalysis -> Observation ->
payload` structure and follow the exact same `LabAnalysis` supersession
mechanism. Superseded spectra, matrices, and image files remain intact and
queryable as real relational rows with zero payload-table duplication.

To prevent a withdrawn or superseded image from blocking a subsequent valid
upload for the same `(AnalysisSeries_ID, Sample_ID, ImageSha256)`,
`UQ_ValueImage_LabImage` is scoped to current lab analyses (for example via a
persisted current/superseded marker kept consistent with `LabAnalysis` plus a
filtered unique index).

### 3. Withdrawing a mistaken result without replacement

Withdrawing a lab result uses the same mechanism: set `SupersededAt`,
`SupersededByPerson_ID`, and `SupersededReason` while leaving
`SupersededBy_ID = NULL`.

- The withdrawn row drops out of `UQ_LabAnalysis_CurrentIdentity`, freeing that
  `(LabExperiment_ID, AnalysisSeries_ID, Sample_ID, Replicate)` slot if a valid
  measurement is entered later.
- Default charts and exports exclude the row, while history views render it
  struck through with `"Withdrawn by <person> on <date>: <reason>"`.

### 4. Review status on corrected `Approved` results

When an `Approved` lab result is superseded:

- The superseded row retains `ReviewStatus = Approved` along with its original
  `ReviewedByPerson_ID` and `ReviewDateTime`, preserving the truthful record
  that the old number had been approved prior to supersession.
- The replacement row is always created with `ReviewStatus = Pending`,
  `ReviewedByPerson_ID = NULL`, and `ReviewDateTime = NULL`, because the new
  value has not been reviewed.
- Any authorized writer for the experiment may supersede an `Approved` result;
  lab staff are never blocked from fixing a known error, while review approval
  is never carried over unreviewed.

### 5. Idempotency and Drop-to-Sync behaviour

- **Correction endpoint (`POST /lab/analyses/{lab_analysis_id}/correct`):**
  Locks the target `LabAnalysis` row (`UPDLOCK` on SQL Server / `FOR UPDATE` on
  PostgreSQL). If the target is already superseded (`SupersededBy_ID IS NOT
  NULL`), the API compares the requested replacement payload (value, result
  state/limit, quality code, sample, procedure, analyst, instrument, notes)
  against the existing replacement row:
  - Identical payload -> return `200 OK` with the existing replacement
    `lab_analysis_id` (no duplicate row created).
  - Different payload -> return `409 Conflict` naming the current replacement
    ID so the caller corrects the latest version instead of branching.
- **Withdrawal endpoint (`POST /lab/analyses/{lab_analysis_id}/withdraw`):**
  Locks the target row. If already withdrawn (`SupersededAt IS NOT NULL AND
  SupersededBy_ID IS NULL`), return `200 OK` idempotently; if already replaced,
  return `409 Conflict`.
- **Re-importing an edited spreadsheet (Drop-to-Sync):**
  `import_engine/sync.py` hashes each row's natural identity key
  `(sampling_point, sample_datetime_start, sample_kind, sample_replicate,
  parameter, lab, replicate)` and content hash. When a user edits a cell in an
  already-imported workbook and re-drops it, `sync.py` classifies only modified
  rows as `Changed` and all others as `Unchanged`. The UI displays the diff,
  prompts for a correction reason (per batch or per changed row), and invokes
  the correction endpoint for `Changed` rows only — never inserting duplicate
  replicates. Re-dropping the same edited file classifies 100% of rows as
  `Unchanged` and writes nothing.

### 6. Sensor quality-code history (`ObservationQualityHistory`)

Sensor quality-code changes do **not** supersede `Observation` rows. Bulk QC
operations routinely re-flag tens of thousands of timestamps at once; cloning
`Observation` and `Value` rows on every flag change would bloat multi-million-row
time-series tables, conflict with `UQ_Obs_Channel (Channel_ID, Timestamp,
ValueKind_ID)`, and fragment `ProcessingLineage` references.

Instead, sensor QC edits append rows to a dedicated table:

- `ObservationQualityHistory`:
  `ObservationQualityHistory_ID`, `Observation_ID`, `PreviousQualityCode_ID`,
  `NewQualityCode_ID`, `ChangedByPerson_ID`, `ChangedAt`, `Reason`, `OrgId`
  (protected by org-scoped RLS).
- `Value.QualityCode` (and `ValueVector`/`ValueMatrix`/`ValueImage` quality
  columns) continues to hold the current code for fast time-series reads; every
  change inserts one history row in the same transaction with mandatory
  `Reason`, `ChangedByPerson_ID`, and `ChangedAt`.
- Raw sensor numeric values remain immutable; cleaned or corrected sensor
  series are always stored as derived channels via
  [Processing Lineage](../architecture/processing_lineage.md) and
  [ADR-0005](0005-processing-kind-split.md).

## Worked examples

Examples 1-3 use fictional experiment `Weekly Lab — 2026-06-16`
(`LabExperiment_ID = 80`), series `Final effluent COD`
(`AnalysisSeries_ID = 12`), sample `EFF-0616` (`Sample_ID = 301`),
`Replicate = 1`.

### 1. Typo corrected twice (`430.0 -> 43.0 -> 44.5 mg/L`)

| `LabAnalysis_ID` | `Observation_ID` | `Value` | `ReviewStatus` | `SupersededBy_ID` | `SupersededAt` | `SupersededByPerson` | `SupersededReason` | Current? |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `410` | `9010` | `430.0` | `Approved` (Marie, Jun 17) | `411` | `2026-06-18T14:05Z` | Simon | `Decimal point typo from bench sheet` | No (struck through) |
| `411` | `9011` | `43.0` | `Pending` | `412` | `2026-06-18T14:20Z` | Simon | `Applied blank subtraction per SM 5220 D` | No (struck through) |
| `412` | `9012` | `44.5` | `Pending` | `NULL` | `NULL` | `NULL` | `NULL` | **Yes** |

- Default charts, exports, and means see only `412` (`44.5`).
- With "Show corrections" enabled, the sheet renders `44.5` alongside
  `~~43.0~~` and `~~430.0~~` (with the original `Approved` badge on `410`,
  author, timestamp, and reason).
- Re-sending the first correction (`410 -> 43.0`) returns `200 OK` pointing to
  `411`; attempting to correct `410` to `45.0` returns `409 Conflict` directing
  the client to correct `412`.

### 2. Mistaken result withdrawn with no replacement

| `LabAnalysis_ID` | `Observation_ID` | `Value` | `SupersededBy_ID` | `SupersededAt` | `SupersededByPerson` | `SupersededReason` | Current? |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `420` | `9020` | `18.2` | `NULL` | `2026-06-18T15:00Z` | Alice | `Entered under Final effluent instead of Influent` | No (withdrawn) |

Default reads omit `420`, and `UQ_LabAnalysis_CurrentIdentity` is immediately
available if a genuine Final effluent measurement is recorded later.

### 3. Replacing a misfiled lab microscopy picture (`ValueImage`)

| `LabAnalysis_ID` | `Observation_ID` | `ValueImage.StoragePath` | `SupersededBy_ID` | `SupersededReason` | Current? |
| --- | --- | --- | --- | --- | --- |
| `430` | `9030` | `uploads/lab_images/80/wrong_tank.jpg` | `431` | `Uploaded Bioreactor 2 photo instead of Bioreactor 4` | No (file kept on disk, struck through) |
| `431` | `9031` | `uploads/lab_images/80/bio4_400x.jpg` | `NULL` | `NULL` | **Yes** |

### 4. Bulk sensor quality-code update (`ObservationQualityHistory`)

Channel `101` (`NH4-A`), 500 observations from `2026-06-10 08:00` to
`2026-06-12 08:00` flagged `Suspect` after discovering probe fouling:

- `Value.QualityCode` is updated from `NULL` (or `1 = Accepted`) to `2 =
  Suspect` on those 500 `Observation_ID`s.
- 500 rows are appended to `ObservationQualityHistory`:
  `(Observation_ID = 70001..70500, PreviousQualityCode_ID = NULL,
  NewQualityCode_ID = 2, ChangedByPerson_ID = Simon,
  ChangedAt = '2026-06-12T13:10Z',
  Reason = 'Probe membrane fouled before scheduled cleaning')`.
- The sensor `Observation` count stays at 500, `UQ_Obs_Channel` is untouched,
  and all prior quality states remain queryable as relational history.

## Consequences

- Every lab read query, view, and export must include `SupersededAt IS NULL` by
  default; a regression test suite guards against accidentally leaking
  superseded rows into default summaries or plots.
- Historical lab spectra, matrices, and images remain first-class relational
  rows without duplicating payload tables.
- Filtered unique indexes (`UQ_LabAnalysis_CurrentIdentity` and
  `UQ_LabAnalysis_SupersededBy`) work identically on SQL Server and PostgreSQL
  ([ADR-0009](0009-sql-server-and-postgresql-runtime.md)).
- Sensor QC history scales cleanly with bulk flag updates without disturbing
  `Observation` cardinality or processing lineage.

## Alternatives rejected

- **Separate history tables (`LabAnalysisHistory` + four payload history tables
  or JSON blobs):** Either duplicates all four payload schemas (`Value`,
  `ValueVector`, `ValueMatrix`, `ValueImage`) or serializes binary/spectral
  payloads into JSON, breaking relational queries and historical visualization.
- **Superseding sensor `Observation` rows on `QualityCode` changes:** Bloats
  multi-million-row sensor tables on bulk QC edits, violates `UQ_Obs_Channel`,
  and complicates `ProcessingLineage`.
- **Hard-deleting mistaken lab entries:** Destroys audit history and makes it
  impossible to prove why a reported number disappeared.
- **Carrying `ReviewStatus = Approved` onto replacement rows:** Fabricates
  institutional approval for a value the reviewer never saw.
