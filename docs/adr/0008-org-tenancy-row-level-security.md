# Organization tenancy enforced by row-level security

## Status

accepted

## Context

The platform is opening to collaborators outside modelEAU. Until now there is no
authorization layer: any logged-in user can read, edit or delete every row, signup
is open, and one service token acts everywhere. Several organizations must coexist
in one database, each with private data, while some finished data is handed to
other organizations.

The API is the only application client of the database, but SSMS, ETL and
reporting users also connect directly. The API exposes generic CRUD over roughly
70 tables, so a single forgotten `WHERE OrgId = ...` would leak data.

## Decision

**Shared schema, one active organization per session, SQL Server row-level
security (RLS) as the org boundary; roles inside an organization enforced by the
API.**

- Every org-owned table carries `OrgId`. A security policy adds a FILTER and a
  BLOCK predicate comparing it to `SESSION_CONTEXT(N'OrgId')`. The predicate has no
  admin bypass.
- `OrgId` defaults from session context, so application code never supplies it,
  and the BLOCK predicate rejects writes into another organization.
- `Value` has no `OrgId`. Its predicate looks up its parent `Observation`. Copying
  `OrgId` onto `Value` happens only if measurements show the lookup is too slow.
  RLS does not apply to tables read inside a predicate function. The lookup
  therefore applies the `Observation` predicate itself instead of relying on
  `Observation`'s policy. The same predicate covers every child of `Observation`
  (`ValueVector`, `ValueMatrix`, `ValueImage`, …).
- Temporal history tables get their own predicate, because SQL Server does not
  carry a policy from the current table to its history table.
- Global (no `OrgId`): vocabulary (Unit, Parameter, `*Kind`, QualityCode,
  EquipmentModel), Watershed, LandUse, HydrologicalCharacteristics, Laboratory.
  Everything else, Person included, is org-owned.
- **Pooled connections:** each checkout calls `sp_set_session_context` with
  `@read_only = 1` for the request's organization. Each return to the pool runs
  `sp_reset_connection` through the SQLAlchemy `reset` pool event. ODBC
  driver-manager pooling is not used, because on Linux it does not reset session
  state.
- **The only data crossing the org boundary is a shared Dataset.** A Dataset with a
  fixed date range can be shared read-only with selected organizations. The
  predicate admits rows whose channel belongs to a dataset shared with the session's
  organization, with a timestamp inside that dataset's range. Sharing freezes the
  dataset's channel list and dates.
- **Collaborators from outside join as guests** of the host organization rather
  than through organization-to-organization campaign sharing. Their data belongs to
  the host organization.
- **Roles** (enforced by FastAPI dependencies):
  - Platform admin: creates organizations. Enters any organization as its admin,
    and each entry is audited.
  - Org roles: `admin`, `member` (reads all of the org's data, creates entities, and
    edits only what they created), `guest` (only their campaigns).
  - Campaign roles: `admin`, `editor`, `viewer`. `CampaignChannel` defines what a
    campaign contains.
- The active organization is a claim in the signed access token. Switching
  organization reissues the token after checking membership.
- The global service token is replaced by per-organization service tokens.
  Database init and migration scripts use a separate owner login outside the API.

## Consequences

- A missing filter in API code cannot leak another organization's rows.
  Within-organization role checks (guests, campaign roles) are API-only and rely
  on tests.
- Cross-organization queries are impossible by construction. A user who belongs to
  several organizations sees one at a time.
- Direct database users see nothing until they set session context, so the default
  fails closed.
- Image files are protected indirectly: their endpoints resolve the owning row
  first, and RLS hides it.
- The development database moves off retired Azure SQL Edge to SQL Server 2025
  (2022 as fallback), so that RLS behavior matches production.
- Shipped as schema v2.7, with a migration and a rollback. Existing data and users
  belong to the `modelEAU` organization.
- On PostgreSQL the same boundary is built from `CREATE POLICY` and
  `current_setting('app.org_id')`, and the organization stamp is not read-only;
  see [ADR-0009](0009-sql-server-and-postgresql-runtime.md).

## Alternatives rejected

- **App-layer scoping only:** simpler, but every endpoint has to remember the filter
  and nothing fails closed.
- **Organization-to-organization campaign sharing:** reverse grants plus
  partner-owned rows inside another org's campaign. Guests cover the real need.
- **An admin bypass inside the predicate:** a single flag would unlock every row.
