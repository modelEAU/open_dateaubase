# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

**Primary — researchers managing WRRF monitoring data.** Graduate students, academics,
and lab/field staff at water resource recovery facilities and research groups.
They understand water-quality concepts (parameters, campaigns, samples) but not the
database schema, and they are not IT professionals. Their job: register, ingest,
browse, and share their monitoring data and its context without touching SQL.

**Secondary — outside collaborators (guests).** Cooperators admitted to a host
organization for specific campaigns only; anything they add belongs to the host
organization.

**Operators — platform admins.** Create organizations and can enter any of them as
its admin. They never work across several organizations at once.

The product serves **multiple research organizations (tenants)**; modelEAU is one
organization among them, not the whole audience.

## Product Purpose

open_datEAUbase is a relational database, REST API, and web app that let water
resource recovery facilities store continuous sensor data and discrete lab
measurements **along with their context**, so the data is correctly interpreted in
data mining, modelling, and decision support. Success means a researcher can
manage, import, browse, and share their data without knowing the schema.

## Positioning

Three claims hold together and are the point:

1. **Context travels with the data.** Every measurement carries its *pedigree* —
   sampling point, process unit, site, campaign, responsible person — resolved at
   read and export time, not just a value and a timestamp.
2. **Transformation provenance.** A processing-step lineage DAG records how each
   derived stream was computed from upstream streams.
3. **Cause vs data-quality discipline.** A strict, vocabulary-enforced split between
   plant events (causes that were true whether or not anyone measured) and
   annotations (verdicts on the data), joined optionally by a causal reference.

## Operating Context

- Facility monitoring: field sensor channels and laboratory analysis series, grouped
  into **campaigns** with a responsible person and collaborators.
- Data arrives as sensor signals (scalar, spectral/vector, distribution/matrix, image)
  and as lab results against samples; both are ingested through guided forms.
- Operational life is recorded as **Events** (plant logbook: calibrations,
  maintenance, failures, site visits), distinct from **Annotations** on data quality.
- Data is exported as CSVs plus a metadata YAML carrying pedigree per row.
- Runs self-hosted via `docker-compose` (MSSQL + FastAPI + Streamlit); documentation
  site is MkDocs. Python 3.12 with `uv`.

## Capabilities and Constraints

- **Confirmed functionality:** CRUD for reference and core entities; ingest of
  scalar/vector/matrix/image sensor data, lab results, sheet imports, and a column
  mapper; time-series exploration and plotting; site / field-system / campaign
  wizards; organization tenancy (organizations, memberships, campaign roles, guests,
  read-only dataset shares); Events and Annotations with controlled `Kind`
  vocabularies.
- **Data layer:** FastAPI REST API over HTTP (the app never imports the DB directly);
  MSSQL / Azure SQL Edge; schema **v2.2.0** (Observation hub table with per-type
  payload tables). Core library in `src/open_dateaubase/`.
- **Undecided / deferred:** real authentication (a session-state stub is used; no
  external auth provider yet), Marimo pages, Plotly Dash dashboards, sensor-status
  management UI, and a lineage visualizer.
- **Terminology:** canonical terms live in `CONTEXT.md` (Stream, Provenance vs
  Pedigree, Event, EventKind, Annotation, Recording, Kind, Organization, Membership,
  Campaign Role, Guest, Dataset Share). Use those meanings.

## Brand Commitments

- Name: **dat*EAU*base** / `open_datEAUbase`, from the modelEAU group.
- Voice on entry: "modelEAU's open-source water quality data management system".
- License: **CC-BY 4.0**. Canonical citation: Plana et al. (2019), *Water Quality
  Research Journal*.
- An incumbent visual language ("Data-Dense Dashboard") is documented in
  `docs/design-system.md` and `.streamlit/config.toml`; treat it as the existing
  identity to preserve, not as product truth to restate here.

## Evidence on Hand

- `docs/` — full MkDocs documentation: tutorials, how-to guides, explanation,
  architecture notes, ADRs (0001–0009), and schema references.
- `docs/design-system.md` — incumbent UI tokens and component rules.
- `CONTEXT.md` — canonical domain glossary.
- `docs/diagrams/` — 15 entity/schema diagrams (PNG).
- `schema_dictionary/` — YAML table and column definitions.
- `.planning/` — project overview, roadmap, and accumulated technical decisions.
- `.planning/PROJECT.md`, `README.md`, `docs/getting-started.md`.
- **Absences not to fabricate:** no logo or brand-mark assets found; no customer
  logos, testimonials, pricing, or performance benchmarks. Sample/demo data only.

## Product Principles

1. **Context is not optional.** A value without its pedigree and provenance is not
   usable; keep them attached through storage, query, and export.
2. **Meet the researcher where they are.** Never expose the schema or ask a storage
   question. If a grad student needs a docstring to understand a control, the design
   has failed.
3. **Record once, let the vocabulary classify.** The user says what happened; the
   Kind decides whether it becomes an event or an annotation.
4. **Open and self-hostable.** One command brings up the whole stack; no managed-cloud
   dependency, CC-BY by default.

## Accessibility & Inclusion

- Text contrast at least 4.5:1; status is never conveyed by color alone (a colored dot
  **and** a text label).
- Tabular figures on data columns; monospace for IDs and timestamps.
- Hover transitions 150–300ms and respect `prefers-reduced-motion`.
- Icons are SVG/Streamlit, never emoji as structural icons.
