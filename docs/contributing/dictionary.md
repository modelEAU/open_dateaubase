# Contributing to the Schema Dictionary

## Overview

The YAML schema dictionary is the **single canonical source of truth** for the entire database schema, controlled vocabularies, row-level security policies, API base models, and reference documentation.

| Source | Location | Drives |
|---|---|---|
| Table YAML files | `schema_dictionary/tables/*.yaml` | SQL DDL, seed SQL (`seed_data`), RLS policies (`row_level_security`), API base schemas (`api/v1/schemas/_generated.py`), Streamlit form metadata, interactive ERD, `tables.md`, `valuesets.md` |
| View YAML files | `schema_dictionary/views/*.yaml` | SQL `CREATE OR ALTER VIEW`, interactive ERD, `views.md` |

All YAML files are loaded and validated by `open_dateaubase.schema_dictionary`.

---

## Add a column to an existing table

1. Open the table's YAML file in `schema_dictionary/tables/`.

2. Add the column entry under `columns:` with all required fields:

    ```yaml
    - name: NewColumn
      logical_type: string
      max_length: 100
      nullable: true
      description: "What this column stores."
    ```

3. If the column is a foreign key, add the `foreign_key:` block and a corresponding index:

    ```yaml
    - name: OtherTable_ID
      logical_type: integer
      nullable: true
      description: "FK to OtherTable."
      foreign_key:
        table: OtherTable
        column: OtherTable_ID
    ```

    Under `indexes:`:

    ```yaml
    indexes:
      - name: IX_ThisTable_OtherTable
        columns: [OtherTable_ID]
    ```

4. Validate and regenerate derived artifacts:

    ```bash
    uv run pytest
    ```

5. Generate a migration script (diff the current tables dir against the previous
   snapshot, or provide old/new dirs explicitly):

    ```bash
    uv run python -m tools.schema_migrate \
        --from-dir schema_dictionary/tables \
        --from-version <old_version> \
        --to-dir schema_dictionary/tables \
        --to-version <new_version> \
        --platform mssql \
        --output-dir migrations/
    ```

!!! warning
    Every schema change requires a migration script AND a rollback script before merging.

---

## Add a new table

1. Create `schema_dictionary/tables/NewTable.yaml`. The filename must match the `table.name` value exactly (case-sensitive).

    ```yaml
    _format_version: "1.0"
    table:
      name: NewTable
      schema: dbo
      description: "What this table stores."
      columns:
        - name: NewTable_ID
          logical_type: integer
          nullable: false
          identity: true
          description: "Auto-generated primary key."
        - name: Label
          logical_type: string
          max_length: 255
          nullable: false
          description: "A short label."
      primary_key: [NewTable_ID]
    ```

2. If the table is tenant-scoped, include the `OrgId` (and optionally `OwnerAccount_ID`) columns and configure `row_level_security:` if shared-read rules apply (see [Schema Dictionary Format](../architecture/schema_dictionary_format.md)).

3. Validate:

    ```bash
    uv run pytest
    ```

4. Generate the migration script:

    ```bash
    uv run python -m tools.schema_migrate \
        --from-dir schema_dictionary/tables \
        --from-version <old_version> \
        --to-dir schema_dictionary/tables \
        --to-version <new_version> \
        --platform mssql \
        --output-dir migrations/
    ```

!!! tip
    Supported logical types: `integer`, `biginteger`, `smallinteger`, `float`, `float64`, `float32`, `boolean`, `timestamp`, `timestamptz`, `date`, `string` (requires `max_length`), `text`, `decimal` (requires `precision` + `scale`), `binary`, `binary_large`.

---

## Add a controlled vocabulary (`seed_data`)

Controlled vocabularies are modeled as dedicated lookup tables (for example `CampaignKind`, `SiteKind`, `PersonRole`) with a `seed_data:` list inside the table's YAML file. Seeded rows are emitted into `v{version}_seed_{platform}.sql` and documented automatically in [Value Sets](../reference/valuesets.md).

1. Create or edit `schema_dictionary/tables/<LookupTable>.yaml` and add a `seed_data:` block:

    ```yaml
    _format_version: "1.0"
    table:
      name: MyKind
      schema: dbo
      description: "Controlled vocabulary for MyField."
      columns:
        - name: MyKind_ID
          logical_type: integer
          nullable: false
          identity: true
          description: "Surrogate primary key"
        - name: Name
          logical_type: string
          max_length: 100
          nullable: false
          description: "Name of the kind"
        - name: Description
          logical_type: string
          max_length: 300
          nullable: true
          description: "Explanation of this kind"
      primary_key: [MyKind_ID]
      seed_data:
        - { MyKind_ID: 1, Name: "Option1", Description: "First allowed value." }
    ```

2. Reference `<LookupTable>(<LookupTable>_ID)` via `foreign_key:` from domain tables.

3. Add `<LookupTable>` to `schema_dictionary/erd_groups.yaml` so it appears in the appropriate thematic group in the ERD.

---

## Add a view

1. Create `schema_dictionary/views/ViewName.yaml`. The filename must match `view.name` exactly.

    ```yaml
    _format_version: "1.0"
    view:
      name: ViewName
      schema: dbo
      description: "What this view shows."
      view_definition: |
        SELECT t.Col1, t.Col2
        FROM [dbo].[SomeTable] t
        WHERE t.Active = 1
      columns:
        - name: Col1
          sql_data_type: INT
          source_table: SomeTable
          source_column: Col1
          description: "The first column."
        - name: Col2
          sql_data_type: NVARCHAR(255)
          source_table: SomeTable
          source_column: Col2
          description: "The second column."
    ```

2. Validate:

    ```bash
    uv run pytest
    ```

!!! note
    Views do not need migration scripts. `CREATE OR ALTER VIEW` is idempotent and is included in the generated DDL automatically.

---

## Regenerate derived artifacts and documentation

After any YAML change, regenerate the SQL scripts, docs, and Pydantic API base schemas:

```bash
VERSION=$(uv run python -c "import yaml; print(yaml.safe_load(open('schema_dictionary/version.yaml'))['schema_version'])")
uv run python scripts/generate_from_yaml.py \
    schema_dictionary/tables \
    schema_dictionary/views \
    docs/reference \
    docs/assets \
    sql_generation_scripts \
    mssql \
    "$VERSION"
```

Then generate the PostgreSQL scripts beside them. The docs are written to a scratch directory because the committed reference pages come from the SQL Server run:

```bash
uv run python scripts/generate_from_yaml.py \
    schema_dictionary/tables \
    schema_dictionary/views \
    "$(mktemp -d)" \
    "$(mktemp -d)" \
    sql_generation_scripts \
    postgres \
    "$VERSION"
```

A unit test fails while either platform's committed scripts differ from a fresh generation. On a version bump, point `sql/init.sql` and `sql/init_postgres.sql` at the new scripts.

And to build or preview the docs site:

```bash
uv run mkdocs build --strict
uv run mkdocs serve
```
