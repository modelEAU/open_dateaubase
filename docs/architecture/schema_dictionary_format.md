# Schema Dictionary Format Specification

*Version 1.0*

---

## Purpose

This document specifies the YAML format used to define all database tables and views in
`schema_dictionary/`. Each table and view is defined in its own file.
These files are the **single canonical source of truth** for SQL DDL, seed data,
row-level security policies, migration diffing, API base schemas, Streamlit form
metadata, and documentation generation.

---

## Design Goals

| Goal | Decision |
|---|---|
| Platform-agnostic | No MSSQL/PostgreSQL-specific types at this layer; a *type renderer* maps logical types to platform DDL |
| Human-readable | YAML, one file per table or view, reviewed in PRs like code |
| Self-documenting | Every table and column has a `description` field |
| Version-controlled | The file set as a whole is tagged with a schema version |
| Diff-friendly | Flat structure; adding a column = adding a few lines, easy to review |
| Complete | Covers tables, columns, PKs, FKs, unique constraints, indexes, check constraints, `seed_data`, and `row_level_security` |

---

## Logical Types

The `logical_type` field abstracts over SQL dialects. The type renderer (in
`tools/schema_migrate/render.py`) maps logical types to platform SQL types.

| Logical type | MSSQL | PostgreSQL | Notes |
|---|---|---|---|
| `integer` | `INT` | `INTEGER` | |
| `biginteger` | `BIGINT` | `BIGINT` | |
| `smallinteger` | `SMALLINT` | `SMALLINT` | |
| `float` / `float64` | `FLOAT` | `DOUBLE PRECISION` | |
| `float32` | `REAL` | `REAL` | |
| `decimal` | `NUMERIC(p,s)` | `NUMERIC(p,s)` | requires `precision` and `scale` |
| `string` | `NVARCHAR(n)` | `VARCHAR(n)` | `max_length` required; use `max` for unlimited |
| `text` | `NVARCHAR(MAX)` | `TEXT` | unlimited text |
| `boolean` | `BIT` | `BOOLEAN` | |
| `timestamp` | `DATETIME2(p)` | `TIMESTAMP(p)` | `precision` defaults to 7 |
| `timestamptz` | `DATETIMEOFFSET(p)` | `TIMESTAMPTZ` | timezone-aware; `precision` defaults to 7 |
| `date` | `DATE` | `DATE` | |
| `binary` | `VARBINARY(n)` | `BYTEA` | |
| `binary_large` | `VARBINARY(MAX)` | `BYTEA` | |

---

## File Layout

```
schema_dictionary/
  format_version.yaml          # declares the dictionary format version
  version.yaml                 # declares the schema version (data model version)
  erd_groups.yaml              # thematic ERD grouping and colors
  tables/
    {TableName}.yaml           # one file per table, PascalCase
  views/
    {ViewName}.yaml            # one file per view
```

---

## Table File Format

```yaml
_format_version: "1.0"        # always present; validated by tooling
table:
  name: <TableName>            # PascalCase; must match the filename (minus .yaml)
  schema: dbo                  # database schema (dbo for MSSQL, public for PostgreSQL)
  description: "<one sentence>"

  row_level_security:          # optional; configures org-tenancy RLS policy generation
    shared_read:               # optional; grants read access to rows shared across orgs
      columns: [<col>, ...]    # column values bound as @<Col> in the EXISTS predicate
      exists: "<SQL SELECT 1 ... predicate>"
    shared_when_unowned: true  # optional; rows with a NULL OrgId are read by every org
    parent: <OwnerTable>       # optional; a table without OrgId follows this owner's rows

  columns:
    - name: <ColumnName>       # PascalCase
      logical_type: <type>     # see Logical Types table above
      # type modifiers (as needed):
      max_length: <int|"max">  # for string type
      precision: <int>         # for decimal or timestamp
      scale: <int>             # for decimal
      nullable: <true|false>
      identity: <true|false>   # auto-increment / serial; default false
      default: <value|"CURRENT_TIMESTAMP">   # optional
      description: "<one sentence>"          # required for UI tooltips

      # computed column (optional, mssql only): the value is derived by the database
      computed: "<SQL expression>"
      persisted: <true|false>  # store the computed value (required to index or reference it)

      # foreign key (optional)
      foreign_key:
        table: <TableName>
        column: <ColumnName>

  primary_key: [<col>, ...]    # list of column names

  foreign_keys:                # optional; multi-column foreign keys
    - name: FK_<Child>_<Parent>
      columns: [<col>, ...]
      ref_table: <TableName>
      ref_columns: [<col>, ...]

  indexes:                     # optional
    - name: IX_<Table>_<Cols>
      columns: [<col>, ...]
      unique: <true|false>     # default false
      filter: "<SQL predicate>"  # optional; filtered (partial) index

  unique_constraints:          # optional; unique constraints
    - name: UQ_<Table>_<Cols>
      columns: [<col>, ...]

  check_constraints:           # optional
    - name: CK_<Table>_<Description>
      expression: "<SQL expression using column names>"

  no_overlap:                  # optional; periods that must not overlap
    - name: EX_<Table>_NoOverlap
      partition_by: [<col>, ...]   # NOT NULL columns naming the subject
      period: [<start col>, <end col>]
      message: "<what the rule means, shown when a write breaks it>"

  seed_data:                   # optional; canonical rows for controlled-vocabulary lookup tables
    - { <Col1>: <val1>, <Col2>: <val2>, ... }
```

### `seed_data`

Controlled vocabularies (such as `CampaignKind`, `ChannelKind`, `PersonRole`, `SiteKind`, `Unit`) define their canonical rows directly under `seed_data:`. The generator emits `INSERT` statements into `v{version}_seed_{platform}.sql` (wrapping `IDENTITY_INSERT` automatically when the PK has `identity: true`) and renders `docs/reference/valuesets.md` from these blocks.

### `no_overlap`

Rows sharing the `partition_by` columns never have overlapping periods. A period runs from its start up to, but not including, its end; a NULL end leaves it open. Both period columns are timestamps of the same type, and the start is NOT NULL. PostgreSQL keeps the rule with an exclusion constraint (the create script enables `btree_gist`). SQL Server keeps it with a trigger of the same name that raises error 51001 with the rule's message.

### `row_level_security`

Organization-owned tables declare an `OrgId` column referencing `Organization(Organization_ID)`. Tables that permit cross-organization read sharing (such as `Channel`, `Observation`, `AnalysisSeries`, `Dataset`) also declare `row_level_security.shared_read`, specifying the `columns` passed to the inline table-valued predicate function and the `exists` SQL predicate. A table whose `OrgId` is nullable declares `row_level_security.shared_when_unowned: true`: rows without an organization are curated in `seed_data`, every organization reads them, and none can write them. A table without `OrgId` that belongs to an owned row declares `row_level_security.parent`; it is visible and writable exactly when its parent row is. `tools/schema_migrate/render.py` uses this metadata to generate `v{version}_security_{platform}.sql`.

A row never references another organization's row, and the generator derives the keys that guarantee it, so the dictionary states each reference as a plain `foreign_key`:

- A foreign key from a table whose `OrgId` is required to another such table is rendered as a composite key over `(OrgId, <column>)`, under the same name. The referenced table gets the unique key `UQ_<Table>_Org` over `(OrgId, <primary key>)`, unless it declares one over those two columns. A NULL reference is not checked.
- A foreign key to a `shared_when_unowned` table is checked by the security policy on write: it may reference a row without an organization or one of the writing row's organization.
- A table whose `OrgId` may be NULL cannot reference a table whose `OrgId` is required; generation fails.

---

## Naming Conventions

| Element | Convention | Example |
| --- | --- | --- |
| Tables | PascalCase | `Event` |
| Columns | PascalCase with `_ID` suffix for surrogate/FK columns | `Stream_ID`, `Equipment_ID` |
| Files | Match table name | `Event.yaml` |
| PKs | `PK_{Table}` | `PK_Channel` |
| FKs | `FK_{Child}_{Parent}` | `FK_Value_Observation` |
| Indexes | `IX_{Table}_{Cols}` | `IX_Observation_Timestamp` |
| Unique | `UQ_{Table}_{Cols}` | `UQ_Channel_SignalStream` |
| Checks | `CK_{Table}_{Desc}` | `CK_Channel_HasOrigin` |
| No overlap | `EX_{Table}_NoOverlap` | `EX_EquipmentWiringHistory_NoOverlap` |
| Defaults | `DF_{Table}_{Col}` | `DF_Channel_ChannelKind_ID` |

---

## Example — Lookup Table with `seed_data`

```yaml
# schema_dictionary/tables/PersonRole.yaml
_format_version: "1.0"
table:
  name: PersonRole
  schema: dbo
  description: "Controlled vocabulary of person roles within an organization or project."
  columns:
    - name: PersonRole_ID
      logical_type: integer
      nullable: false
      identity: true
      description: "Surrogate primary key"
    - name: Name
      logical_type: string
      max_length: 100
      nullable: false
      description: "Name of the person role"
    - name: Description
      logical_type: string
      max_length: 300
      nullable: true
      description: "Explanation of this person role"
  primary_key: [PersonRole_ID]
  seed_data:
    - { PersonRole_ID: 1, Name: "MSc", Description: "Master of Science student" }
```

---

## Example — Table with TPT Inheritance, RLS, FKs, Computed Columns, and Filtered Indexes

```yaml
# schema_dictionary/tables/Channel.yaml (abridged)
_format_version: "1.0"
table:
  name: Channel
  schema: dbo
  description: "Invariant descriptor for a measurement stream (sensor channel)."
  row_level_security:
    shared_read:
      columns: [Stream_ID]
      exists: >
        SELECT 1 FROM dbo.[DatasetChannel] AS dc
        JOIN dbo.[DatasetShare] AS s ON s.[Dataset_ID] = dc.[Dataset_ID]
        WHERE dc.[Channel_ID] = @Stream_ID
          AND dc.[OrgId] = @OrgId AND s.[OrgId] = @OrgId
          AND s.[Organization_ID] = CAST(SESSION_CONTEXT(N'OrgId') AS int)
  columns:
    - name: Stream_ID
      logical_type: integer
      nullable: false
      identity: false
      description: "Shared primary key (table-per-type inheritance) to Stream.Stream_ID."
      foreign_key:
        table: Stream
        column: Stream_ID
    - name: SignalInterface_ID
      logical_type: integer
      nullable: true
      description: "The SignalInterface publishing this tag; NULL for derived channels."
      foreign_key:
        table: SignalInterface
        column: SignalInterface_ID
    - name: TagName
      logical_type: string
      max_length: 200
      nullable: true
      description: "Tag string as published by the SignalInterface."
    - name: ChannelKind_ID
      logical_type: integer
      nullable: false
      default: 1
      description: "Kind of information this Channel carries (1=Value, 2=Status, 3=Alarm, 4=Uncertainty)."
      foreign_key:
        table: ChannelKind
        column: ChannelKind_ID
    - name: OrgId
      logical_type: integer
      nullable: false
      default: "CAST(SESSION_CONTEXT(N'OrgId') AS int)"
      description: "Owning organization enforced by row-level security"
      foreign_key:
        table: Organization
        column: Organization_ID
  primary_key: [Stream_ID]
  indexes:
    - name: UQ_Channel_SignalStream
      columns: [SignalInterface_ID, TagName, Parameter_ID, DataProvenanceKind_ID]
      unique: true
      filter: "[ProducedByStep_ID] IS NULL"
```

---

## Validation Rules (enforced by tooling)

1. `_format_version` must be present and match a known version.
2. `table.name` must match the filename (case-sensitive, minus `.yaml`).
3. All columns in `primary_key` must exist in `columns`.
4. All FK `table` references must correspond to an existing YAML file.
5. All FK `column` references must exist in the referenced table's YAML.
6. Index/constraint column references must exist in the table.
7. No duplicate column names within a table.
8. `identity: true` is only valid on `integer` and `biginteger` columns.
9. `max_length` is required when `logical_type: string`.
10. `precision` and `scale` are required when `logical_type: decimal`.
