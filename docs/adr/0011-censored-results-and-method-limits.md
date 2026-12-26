# Censored results, missing values, and laboratory method limits

Date: 2026-12-24

## Status

Accepted

## Context

Water-quality measurements frequently fall below a method's limit of detection
(LOD) or limit of quantification (LOQ), exceed an instrument's or analytical
method's measuring range (including saturated online probes and "too many to
count" colony plates), or yield no value at all because an analysis failed or a
sample was lost.

Until now the schema has had no dedicated representation for measurement
censoring or non-results:

- `Value`, `ValueVector`, and `ValueMatrix` store only a nullable `Value` and a
  `QualityCode` foreign key.
- `QualityCode` conflates data-quality judgements (`Accepted`, `Suspect`,
  `Rejected`, `Outlier`) with censoring categories (`4 = BelowLoD`,
  `5 = AboveLoQ`), both marked `IsUsable = false`. As a result, a non-detect
  cannot simultaneously carry a QA review judgement (`Accepted` or `Suspect`)
  without erasing the fact that it was censored.
- There is no column for the numeric limit (for example `0.05 mg N/L` for
  `<0.05`), no way to record a laboratory dilution factor or dated method limits,
  and no structured reason when a measurement has no value (`NULL`).
- Multi-bin payloads (`ValueVector` and `ValueMatrix`) often saturate at
  specific wavelengths or cells (such as short-wavelength UV-Vis absorbance in
  high-COD influent) while the rest of the spectrum remains valid.

## Decision

**Store measurement state explicitly on every value row (`ResultState_ID`,
`LimitValue`, `NoResultReason_ID`) across `Value`, `ValueVector`, and
`ValueMatrix`, keep `QualityCode` strictly for fitness-for-use judgements, and
model dated laboratory method limits with per-analysis dilution factors.**

### 1. Value-row schema shape (Option A)

Two platform-seeded vocabulary tables are added:

- **`ResultState`**
  1. `Measured` — normal quantified value
  2. `BelowLOD` — below limit of detection
  3. `BelowLOQ` — detected, below limit of quantification
  4. `BelowLimit` — below a limit of unstated type (for example `<5` from a
     legacy sheet)
  5. `BelowRange` — below instrument or method lower measuring range
  6. `AboveRange` — above instrument or method upper measuring range (includes
     saturated sensors and TNTC)
  7. `NoResult` — no measurement obtained, for a stated reason
- **`NoResultReason`**
  1. `NotRecorded` — migration fallback for existing bare `NULL` rows only; not
     offered for new UI entries
  2. `AnalysisFailed`
  3. `SampleLostOrInsufficient`
  4. `InstrumentError`
  5. `NotANumberInSource`
  6. `MissingInSource`

Three columns are added to `Value`, `ValueVector`, and `ValueMatrix`:

- `ResultState_ID` (`int NOT NULL DEFAULT 1`, FK -> `ResultState`)
- `LimitValue` (`float NULL`, in the stream's unit; `NULL` when the limit is
  unknown)
- `NoResultReason_ID` (`int NULL`, FK -> `NoResultReason`)

A database `CHECK` constraint enforced identically on SQL Server and PostgreSQL
restricts valid combinations:

| `ResultState_ID` | `Value` | `LimitValue` | `NoResultReason_ID` |
| --- | --- | --- | --- |
| `1` (`Measured`) | `IS NOT NULL` | `IS NULL` | `IS NULL` |
| `2` (`BelowLOD`) | `IS NULL` | `NULL` or numeric | `IS NULL` |
| `3` (`BelowLOQ`) | `NULL` or numeric (estimate) | `NULL` or numeric | `IS NULL` |
| `4` (`BelowLimit`) | `IS NULL` | `IS NOT NULL` | `IS NULL` |
| `5` (`BelowRange`) | `IS NULL` | `NULL` or numeric | `IS NULL` |
| `6` (`AboveRange`) | `IS NULL` | `NULL` or numeric | `IS NULL` |
| `7` (`NoResult`) | `IS NULL` | `IS NULL` | `IS NOT NULL` |

On PostgreSQL, an additional `CHECK` constraint prohibits `NaN`, `Infinity`,
and `-Infinity` in both `Value` and `LimitValue` (SQL Server `float` already
rejects IEEE non-finite values).

### 2. Separation from `QualityCode`

A censored result is **valid data**, not bad data. Keeping `ResultState_ID`
orthogonal to `QualityCode` allows a `BelowLOD` or `AboveRange` result to carry
`Accepted`, `Suspect`, or `Rejected` during QA review without losing its
censoring state.

- `QualityCode` IDs `4` (`BelowLoD`) and `5` (`AboveLoQ`) are retired and their
  IDs are never reused.
- A new `Estimated` (`IsUsable = true`) quality code may be added only if
  needed for non-LOQ estimates; for `BelowLOQ`, the state itself already signals
  that any stored `Value` is an estimate.

### 3. Policy decisions

1. **Estimated values below LOQ are permitted.** When `ResultState_ID =
   BelowLOQ`, `Value` may be `NULL` (when a lab reports only `<LOQ`) or the
   instrument's unquantified estimate (for example `0.08` for a `J`-flagged
   reading below `LimitValue = 0.15`). Because `ResultState_ID` is explicit,
   charts, exports, and statistics never silently mix unquantified estimates
   with `Measured` results.
2. **"Too many to count" (TNTC) is `AboveRange`, not a separate state.**
   Scientifically, TNTC is right-censoring above the plate's upper countable
   limit (consistent with EPA WQX `Present Above Quantification Limit`).
   Adding method-specific states (`TNTC`, `TooTurbid`, `OverScale`) would
   fragment queries and filters. When the counting ceiling is known, it is
   stored in `LimitValue` and `"TNTC"` is recorded in `LabAnalysis.Notes`.
3. **Spectra and matrices store state per bin or cell.** `ResultState_ID`,
   `LimitValue`, and `NoResultReason_ID` live on `ValueVector` and
   `ValueMatrix`, not only on `Observation`. In wastewater UV-Vis spectroscopy,
   short wavelengths (200-245 nm) frequently saturate in high-COD/TSS influent
   while 250-750 nm remain valid for regressions; the same holds for EEM
   fluorescence matrices. API payloads accept an optional per-bin state array
   that defaults to `Measured` when omitted.
4. **Exact range-end readings remain `Measured` by default.** A dissolved-oxygen
   probe reading `0.00 mg/L` in an anaerobic selector is a real measurement, not
   `BelowRange`. Readings are stored as `BelowRange` or `AboveRange` only when
   the source reports an overrange/saturation status or the channel's import
   configuration explicitly opts into clamping detection. Once configured
   instrument ranges exist, the read/review UI can surface an "at range end"
   review cue without altering stored observations.
5. **Dated laboratory method limits and dilution factors are copied at record
   time.** A `MethodLimit` table tracks limits over time per laboratory,
   procedure, parameter, optional sample material, and limit kind (`ValidFrom`,
   `ValidTo`), paired with `LabAnalysis.DilutionFactor`. Data entry and import
   workflows prefill `Value.LimitValue = MethodLimit * DilutionFactor` (and an
   optional `LabAnalysisLimit` snapshot holding both LOD and LOQ). Copying the
   effective limit onto the stored result guarantees that future annual
   recalibrations (under EPA MDL rev. 2 or ISO/IEC 17025) never retroactively
   mutate historical rows. `Value` and `LimitValue` are always stored in
   undiluted sample concentration (the stream's unit).
6. **Ambiguous legacy rows are never guessed during migration.** Historical rows
   with both a numeric `Value` and `QualityCode IN (4, 5)` could mean the stored
   number was the limit itself, half the limit (`LOD/2`), or an estimate below
   LOQ. The migration handles unambiguous rows automatically and halts on
   ambiguous rows:
   - `Value IS NOT NULL` and `QualityCode NOT IN (4, 5)` -> `ResultState_ID = 1`
     (`Measured`), `LimitValue = NULL`, keep `QualityCode`.
   - `Value IS NULL` and `QualityCode = 4` -> `ResultState_ID = 2` (`BelowLOD`),
     `LimitValue = NULL`, `QualityCode = NULL`.
   - `Value IS NULL` and `QualityCode = 5` -> `ResultState_ID = 6`
     (`AboveRange`), `LimitValue = NULL`, `QualityCode = NULL`.
   - `Value IS NULL` and `QualityCode NOT IN (4, 5)` -> `ResultState_ID = 7`
     (`NoResult`), `NoResultReason_ID = 1` (`NotRecorded`), keep `QualityCode`.
   - `Value IS NOT NULL` and `QualityCode IN (4, 5)` -> a pre-check reports
     `(Stream_ID, Name, RowCount, MinVal, MaxVal)` per affected series and
     aborts until the series owner explicitly selects one mapping rule per
     series (`value_is_limit`, `value_is_half_limit`, or
     `value_is_estimate_below_loq`).

### 4. Note on failed image captures (`ValueImage`)

`ValueImage` requires a stored file path and SHA-256 digest, so a failed or
unreadable microscopy capture has no image file to anchor a `ValueImage` row.
Failed image captures are kept out of `ValueImage` and tracked via
`LabAnalysis.Notes` (or a future `LabAnalysis`-level `NoResultReason_ID`) when
microscopy capture workflows are specified.

## Worked examples

All examples below use fictional site `Plant North`, sampling point `Final
effluent`, laboratory `AlphaLab`, and fictional dates.

### 1. Laboratory scalar results (`Value`)

| Report entry | `ResultState` | `Value` | `LimitValue` | `NoResultReason` | `QualityCode` | `DilutionFactor` | `Notes` |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `NH4-N = 1.84 mg N/L` | `Measured` | `1.84` | `NULL` | `NULL` | `Accepted` | `1` | `NULL` |
| `NH4-N = <0.05` (LOD known) | `BelowLOD` | `NULL` | `0.05` | `NULL` | `Accepted` | `1` | `NULL` |
| `NH4-N = ND` (legacy, LOD unknown) | `BelowLOD` | `NULL` | `NULL` | `NULL` | `NULL` | `NULL` | `NULL` |
| `NH4-N = 0.08 J` (LOD 0.05, LOQ 0.15) | `BelowLOQ` | `0.08` | `0.15` | `NULL` | `Accepted` | `1` | `Estimated between LOD (0.05) and LOQ` |
| `NH4-N = <0.15` (`<LOQ`, no estimate) | `BelowLOQ` | `NULL` | `0.15` | `NULL` | `Accepted` | `1` | `NULL` |
| `COD = <5` (legacy, limit type unstated) | `BelowLimit` | `NULL` | `5.0` | `NULL` | `NULL` | `NULL` | `NULL` |
| `COD = >2000` (above vial range) | `AboveRange` | `NULL` | `2000.0` | `NULL` | `Accepted` | `1` | `NULL` |
| `E. coli = TNTC` (300 CFU plate ceiling, 100 mL) | `AboveRange` | `NULL` | `300.0` | `NULL` | `Accepted` | `1` | `TNTC` |
| `E. coli = TNTC` (ceiling unknown) | `AboveRange` | `NULL` | `NULL` | `NULL` | `Accepted` | `1` | `TNTC` |
| `TSS = failed` (filter tore) | `NoResult` | `NULL` | `NULL` | `AnalysisFailed` | `NULL` | `NULL` | `Filter torn` |
| `TSS = —` (bottle broke in transit) | `NoResult` | `NULL` | `NULL` | `SampleLostOrInsufficient` | `NULL` | `NULL` | `Bottle broken` |

### 2. Saturated sensor and logger errors (`Value`, sensor channel)

| Logger / SCADA source row | `ResultState` | `Value` | `LimitValue` | `NoResultReason` | `QualityCode` |
| --- | --- | --- | --- | --- | --- |
| `NH4` probe `14.2 mg/L`, status `OK` | `Measured` | `14.2` | `NULL` | `NULL` | `NULL` |
| `NH4` probe `35.86 mg/L`, status `OverRange` (span `0.10-35.86`) | `AboveRange` | `NULL` | `35.86` | `NULL` | `NULL` |
| `DO` probe `0.00 mg/L`, status `OK` (anaerobic tank) | `Measured` | `0.0` | `NULL` | `NULL` | `NULL` |
| `Turbidity` logger writes `-9999` (configured error sentinel) | `NoResult` | `NULL` | `NULL` | `InstrumentError` | `NULL` |
| `ana::pro` blank cell in `.par` file | `NoResult` | `NULL` | `NULL` | `MissingInSource` | `NULL` |

### 3. Partially saturated UV-Vis spectrum (`ValueVector`, `2026-06-10T14:00:00Z`)

| Bin (wavelength) | `ResultState` | `Value` (Abs/m) | `LimitValue` | `NoResultReason` | `QualityCode` |
| --- | --- | --- | --- | --- | --- |
| `200.0 nm` | `AboveRange` | `NULL` | `500.0` | `NULL` | `NULL` |
| `202.5 nm` | `AboveRange` | `NULL` | `500.0` | `NULL` | `NULL` |
| `250.0 nm` | `Measured` | `142.8` | `NULL` | `NULL` | `NULL` |
| `252.5 nm` | `Measured` | `138.4` | `NULL` | `NULL` | `NULL` |
| `750.0 nm` | `Measured` | `12.1` | `NULL` | `NULL` | `NULL` |

### 4. Diluted sample (`DilutionFactor = 10` on COD)

Method row in `MethodLimit`: `Lab = AlphaLab`, `Procedure = SM 5220 D`,
`Parameter = COD`, `Unit = mg/L`, `ValidFrom = 2026-01-01`, `ValidTo = NULL`,
with `LOD = 5.0`, `LOQ = 15.0`, `UpperRange = 1500.0`.

For a 10x diluted sample (`LabAnalysis.DilutionFactor = 10`):

- Diluted aliquot `<5 mg/L` in vial (`<50 mg/L` in sample):
  `ResultState = BelowLOD`, `Value = NULL`, `LimitValue = 50.0`,
  `DilutionFactor = 10`.
- Diluted aliquot `120 mg/L` in vial (`1200 mg/L` in sample):
  `ResultState = Measured`, `Value = 1200.0`, `LimitValue = NULL`,
  `DilutionFactor = 10`.
- Diluted aliquot `>1500 mg/L` in vial (`>15000 mg/L` in sample):
  `ResultState = AboveRange`, `Value = NULL`, `LimitValue = 15000.0`,
  `DilutionFactor = 10`.

### 5. Method LOD changing over time (`NO3-N` IC column upgrade on `2026-04-01`)

`MethodLimit` rows for `AlphaLab`, `SM 4110 B`, `NO3-N`, `LimitKind = LOD`:

1. `LimitValue = 0.10`, `ValidFrom = 2025-01-01`, `ValidTo = 2026-04-01`
2. `LimitValue = 0.02`, `ValidFrom = 2026-04-01`, `ValidTo = NULL`

Stored `Value` rows:

- Sample taken `2026-03-20` (`<LOD`): `ResultState = BelowLOD`, `Value = NULL`,
  `LimitValue = 0.10`.
- Sample taken `2026-04-05` (`<LOD`): `ResultState = BelowLOD`, `Value = NULL`,
  `LimitValue = 0.02`.

Updating `MethodLimit` on April 1 leaves the March 20 row intact at `0.10`.

## Consequences

- Charts, exports, and summary statistics can distinguish quantified numbers,
  `BelowLOQ` estimates, left/right-censored limits, and missing measurements
  deterministically from database columns without parsing notes or overloading
  `QualityCode`.
- Storage overhead on multi-million-row value tables is bounded to three
  columns (`ResultState_ID`, `LimitValue`, `NoResultReason_ID`).
- All SQL queries and API serializers reading `Value`, `ValueVector`, or
  `ValueMatrix` must account for `ResultState_ID` and `LimitValue` rather than
  assuming every non-NULL `Value` is a quantified measurement (because
  `BelowLOQ` may carry an estimated number).
- `MethodLimit` can ship in a follow-up schema slice immediately after the core
  value-row columns without changing the `Value` table contract.
- Both SQL Server and PostgreSQL enforce the exact same `CHECK` constraints,
  preserving cross-database parity per
  [ADR-0009](0009-sql-server-and-postgresql-runtime.md).

## Alternatives rejected

- **Option B — boolean flags on value rows (`IsBelowLOD`, `IsAboveRange`, …):**
  Allows contradictory flag combinations, provides no column for `LimitValue`,
  and cannot distinguish `NoResult` reasons from censored values.
- **Option C — dual lower/upper bound columns (`LowerBound`, `UpperBound`,
  `LowerBoundKind_ID`, `UpperBoundKind_ID`, `ResultState_ID`,
  `NoResultReason_ID`):** Doubles the column footprint across multi-million-row
  value tables. Wastewater sensors saturate at one end, never in an unmeasured
  middle interval, and lab `LOD < x < LOQ` bounds are already captured by
  `BelowLOQ` (`LimitValue = LOQ`) paired with `MethodLimit`/`LabAnalysisLimit`.
- **Dedicated `TNTC` result state:** Creates a precedent for method-specific
  states that fragment queries and UI filters.
- **Spectrum-wide censoring flag on `Observation` only:** Forces either
  discarding valid wavelengths alongside saturated UV-Vis bins or hiding bin
  saturation altogether.
- **Automatic heuristic migration for legacy `(Value NOT NULL, QualityCode 4/5)`
  rows:** Risks silently misinterpreting `LOD/2` substitutions or estimates as
  method limits.
