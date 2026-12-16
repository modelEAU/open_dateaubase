# Review brief — open_dateaubase (datEAUbase)

Last confirmed by the maintainer: 2026-12-16

## Purpose
`open_dateaubase` (dat*EAU*base) is the reference implementation of a relational database, REST API, web application, file importer, and core Python library for storing and interpreting water resource recovery facility (WRRF) monitoring data *along with their full context* (spatial/organizational pedigree, equipment lifecycles, calibration/fouling history, lab assays, logbook events, data-quality annotations, and raw-to-processed lineage). It supports scientists and engineers investigating operational events, replaying incidents across changing operating conditions and equipment setups, and transparently preparing data for data mining, modeling, publication, and decision support.

## Users and audiences
| Audience | Who | How many | Technical level |
|---|---|---|---|
| End users | University researchers, graduate students, environmental/process engineers, lab & field technicians (in modelEAU and adopting research groups) | ~5–20 per group now; potentially several research groups (~50–100 total across instances) in 2 years *(inferred)* | Domain experts in wastewater/environmental engineering; mixed software/SQL proficiency *(inferred)* |
| Operators | Research lab IT/engineers deploying and administering a group's instance (Windows Server or Linux/Docker) | 1–2 per deploying research group | Moderate sysadmin / Docker / SQL experience *(inferred)* |
| Developers / integrators | Researchers writing Python analysis/modeling scripts (`metEAUdata`, API clients) and SCADA/file ingestion pipelines | ~2–10 per group *(inferred)* | Comfortable with Python, REST APIs, CSV/SCADA formats *(inferred)* |
| Contributors | modelEAU core maintainers and external academic contributors | 1 primary maintainer + small lab team (~2–5 active) | Software & data-modeling engineers / graduate researchers *(inferred)* |

## Stage and lifespan
- Stage: University research platform in active operational use internally, being matured for adoption and self-hosting by other research groups (single-org typical per deployment, multi-org collaboration supported).
- Expected lifespan: Long-term multi-year research infrastructure (5+ years) *(inferred)*.
- Maintainers: 1 primary maintainer (Jean-David Therrien) with a small group of modelEAU lab contributors.

## Deployment and exposure
- Runs on: Currently a single university Windows Server (SQL Server 2025 + NSSM Windows services + nginx proxy) for modelEAU production/staging; Docker Compose stack for local development and containerized deployment. Desired to also be deployable by other groups on an open-source stack (e.g., Linux + PostgreSQL).
- Operated by: The research group hosting each instance (currently modelEAU; future: adopting research groups).
- Network exposure: Currently university intranet only, with a plausible future move to internet-facing access so external research groups can inspect/share data.
- Platforms to support: Windows Server + SQL Server 2025 (mandatory for modelEAU); Docker / Linux (for development and external group adoption); portability toward open-source RDBMS (e.g., PostgreSQL) is a stated goal.

## Data
- Data held or processed: WRRF sensor time series, lab analyses and panels, sampling locations, process units, equipment/wiring/location histories, calibration and fouling records, operational logbook events, data-quality annotations, processing lineage, datasets, and user/person/organization/membership records.
- Sensitivity: Confidential (municipal/utility WRRF operational data often subject to confidentiality agreements) and personal (user accounts, emails, person records, API/service tokens).
- Authoritative copy: The deployed SQL Server database for operational/research data; the Git repository (`schema_dictionary/` + `migrations/`) for schema definitions.

## Threat model (brief)
- Plausible adversaries: Unauthorized users on a university intranet or (if exposed) the public internet; misconfigured or curious users/guests across organization boundaries in multi-org deployments; automated scanners/bots if internet-facing; compromised service tokens or weak deployment defaults when other groups self-host.
- Valuable assets: Confidential municipal/facility monitoring datasets, cross-organization tenant isolation, integrity of scientific data and provenance/audit trails, user credentials and API/service tokens, host server integrity.
- Worst realistic outcome: Cross-tenant data leak between organizations or unauthorized exposure of confidential utility data; silent corruption/tampering of scientific data or provenance; host compromise via insecure deployment scripts or API/app vulnerabilities.
- **ASVS target level:** L2 — Multi-org application handling confidential partner/facility data and user accounts, intended to be shared with external groups and potentially exposed on the internet.

## Scale and performance
- Now: Single research group (1–few orgs), tens of users, tens to hundreds of sensor channels + lab assays, multi-year time series (millions of observation rows) *(inferred)*.
- In two years: Self-hosted instances across multiple research groups, occasional multi-org collaboration/dataset sharing, larger high-frequency SCADA campaigns (tens of millions of rows per instance) *(inferred)*.

## Constraints (reviewers must not recommend against these)
- License: **CC-BY 4.0** (hard constraint). Note: reviewers may note licensing implications for software distribution if relevant, but must not assume it can simply be swapped without maintainer intent.
- **SQL Server 2025 must remain supported** (university IT mandates SQL Server for modelEAU's own deployment). However, SQL Server should *not* be treated as an exclusive lock-in constraint — the maintainer wants the system to be deployable on an open-source stack (e.g., Linux + PostgreSQL) for other research groups, so tight MSSQL-only coupling is fair game to assess.
- Branch under review: `stage` (HEAD `86a8a32`, schema v2.8.0).

## Non-goals
- Real-time SCADA control / PLC actuation (this is a contextual data & investigation platform, not a process controller) *(inferred)*.
- Multi-region SaaS / commercial cloud hosting with billing or high-availability clustering *(inferred)*.

## Decisions already made
| Decision | Why | Reference |
|---|---|---|
| Domain vocabulary (Stream, Provenance vs. Pedigree, Event vs. Annotation, Cause/Effect Test, Control Limit vs. Variable/Measurement Range, Tenancy terms) | Keep domain concepts sharp and prevent conflating causes with data-quality verdicts | [CONTEXT.md](CONTEXT.md) |
| Lab traces plot at sample collection time & `Observation.Timestamp` stores sample collection time | Aligns lab assays temporally with sensor series | [ADR-0001](docs/adr/0001-lab-trace-x-axis.md), [ADR-0002](docs/adr/0002-lab-observation-timestamp-sample-time.md) |
| Exclusive arc for sensor/lab polymorphism & unified Event target | Avoid nullable soup / weak FKs in relational schema | [ADR-0003](docs/adr/0003-exclusive-arc-for-sensor-lab-polymorphism.md), [ADR-0006](docs/adr/0006-unified-event-polymorphic-target.md) |
| Stream supertype (table-per-type) replaces Trace exclusive arc | Unified selection/lineage/annotation anchor across Channels and AnalysisSeries | [ADR-0004](docs/adr/0004-stream-supertype-replaces-trace-xor.md) |
| ProcessingKind split into OperationKind, ChannelTrait, and LabAnalysis review columns | Separate transformations, accumulated traits, and lab review state | [ADR-0005](docs/adr/0005-processing-kind-split.md) |
| No Kind→level DB constraint; enforce cause/effect in vocabulary | Same kind (e.g. Cleaning, PowerOutage) legitimately applies at multiple hierarchy levels | [ADR-0007](docs/adr/0007-kind-level-association.md) |
| Organization tenancy enforced by SQL Server Row-Level Security (RLS) | Defense-in-depth multi-org isolation at the DB layer | [ADR-0008](docs/adr/0008-org-tenancy-row-level-security.md) |
| Data-Dense Dashboard UI design system | Cohesive visual language across Streamlit pages | [docs/design-system.md](docs/design-system.md) |

## Known debt (do not re-report without new evidence)
- The maintainer already suspects the UI and API are less mature/thought-out than the data model, and that some UI features are not fully baked yet — reviewers *should* still identify specific, concrete, evidence-backed defects and unbaked flows (the maintainer wants these surfaced clearly), rather than vague generalities.

## Key user journeys
1. As a researcher or lab operator, I want to configure a site, process units, sampling points, equipment, wiring, and a monitoring campaign, starting from the Streamlit web app or REST API, done when the metadata hierarchy is ready to accept sensor and lab data.
2. As a technician or automated pipeline, I want to ingest sensor time series (via CSV upload or the `table-import` SCADA importer) and lab assay results, starting from raw files, done when observations are stored with accurate timestamps, units, and pedigree.
3. As a scientist, I want to replay an operational incident across sensor time series, lab assays, logbook events, equipment swaps/relocations, calibrations, and data-quality annotations, starting from the Data Explorer and Story pages (Campaign / Equipment / Stream), done when changing operating conditions and equipment setups are transparent.
4. As a scientist or data analyst, I want to trace how a stream was processed from raw to corrected/feature-engineered data and export the data with full pedigree and provenance metadata (including `metEAUdata` interoperability), starting from the UI or API, done when downstream analysis is self-describing and reproducible.
5. As an operator at another research group, I want to deploy and initialize a fresh instance with organization/user setup and authentication, starting from the repository and deployment docs, done when a secure, maintainable instance is running.

### How to run it for review
The local stack is not currently running, but the repo has everything needed to launch it locally via Docker Compose (`.env.docker` is present):
```bash
docker-compose up -d db
docker-compose --profile init up db-init
docker-compose up -d api app
# Web app: http://localhost:8501 (APP_DEV_AUTO_LOGIN=1 in compose)
# API docs: http://localhost:8000/docs
```
Unit tests run without Docker (`uv run pytest tests/unit/`); DB/tenancy/browser tests run against the local Docker stack (`uv run pytest -m db`, `-m tenancy`, `-m browser`), and the importer has its own suite (`uv run --package table-import pytest`).

## Testing
- How tests run (locally / CI): `uv run pytest` (unit + API tests; CI runs `uv run pytest --tb=short -q`, YAML schema validation, `generate_from_yaml.py` smoke test, and `mkdocs build --strict`). DB (`-m db`), tenancy (`-m tenancy`), and Playwright E2E (`-m browser`) tests require a running local stack. Importer tests run via `uv run --package table-import pytest`.
- Least-trusted areas: UI workflows and unbaked UI features, API design/consistency, deployment scripts and stack security.
- Known flaky or slow tests: None reported yet (to be checked by the Tests lens).

## Documentation
- Audiences: End users (researchers/engineers), operators (group sysadmins deploying instances), developers/integrators (API/schema/`metEAUdata` users), and contributors.
- Location: `docs/` (built with MkDocs Material, published to `https://modelEAU.github.io/open_dateaubase/`), `README.md`, `CONTEXT.md`, `docs/adr/`, `schema_dictionary/`.

## Scientific context (scientific profile only)
- Field: Wastewater engineering / Water Resource Recovery Facilities (WRRFs), urban drainage / sewer systems, water quality monitoring, SCADA/P&ID semantic representation, and environmental data provenance.
- Methods and models implemented, with sources:
  | Method / model / equation set | Where in code | Source (DOI or full citation, from the maintainer) |
  |---|---|---|
  | datEAUbase contextual WRRF relational data model (metadata, raw & validated data, provenance/pedigree) | `schema_dictionary/`, `sql/`, `migrations/`, `src/open_dateaubase/` | Plana et al. (2019), *Water Quality Research Journal* 54(1):1–9 (`https://iwaponline.com/wqrj/article/54/1/1/64706/Towards-a-water-quality-database-for-raw-and`) |
  | Sensor measurement range, variable range, and data-quality / monitoring concepts (IWA Ch3 D3.6, D3.7) | `CONTEXT.md`, `schema_dictionary/`, `api/`, `app/` | IWA monitoring / WRRF data-quality guideline referenced in `CONTEXT.md` (exact citation/DOI to be verified by SCI lens) |
  | Calibration, fouling, and SPC control-limit tracking | `api/v1/endpoints/calibration.py`, `app/pages/calibration_fouling.py`, `schema_dictionary/` | Standard calibration/drift & SPC concepts (traceability & equations to be verified by SCI lens) |
  | Time-series processing lineage & `metEAUdata` bridge | `src/open_dateaubase/lineage.py`, `src/open_dateaubase/meteaudata_bridge.py`, `api/v1/endpoints/lineage.py` | modelEAU `metEAUdata` framework (citation/repo to be verified by SCI lens) |
  | Semantic representations of sewer systems and WRRFs at SCADA and P&ID levels | `schema_dictionary/` (process units, sampling points, signal interfaces, control loops, equipment) | Recent literature on semantic representations of sewer systems & WRRFs at SCADA/P&ID level (to be surveyed & resolved via Crossref/OpenAlex by SCI lens) |
- Prior work built on or departed from; reference implementations to agree with: Builds directly on Plana et al. (2019) (datEAUbase v1) and integrates with `metEAUdata`; should be evaluated against recent SCADA/P&ID semantic models for sewer systems and WRRFs.
- Domain conventions (nomenclature, units and bases, vocabularies, data standards): WRRF process/monitoring nomenclature (IWA conventions), explicit units and parameter-unit relationships, measurement range vs. variable range vs. control limit distinction (`CONTEXT.md`), timestamps at sample collection time (ADR-0002), controlled vocabularies for event/annotation/operation kinds.
- Claims the software supports: Scientific exploration, incident replay, transparent data lineage (raw → corrected → feature-engineered), reproducible modeling/data mining, publication support, and decision support.
- Verification and validation evidence that exists: To be assessed by the SCI and Tests lenses.
- Validity domain: WRRF and sewer-system monitoring campaigns (online sensors, SCADA tags, grab/composite lab assays, operational logbooks).
- Reproducibility and citation expectations: Research-grade reproducibility of exported datasets with pedigree & provenance metadata; citable software/schema for academic reuse by other research groups.

## Maintainer's concerns
- UI and API may not be as well thought-out as the data model.
- Deployment scripts and the stack in general may not be secure enough to share confidently with other research groups (and for potential future internet exposure).
- Some features in the UI may not be fully baked yet (accumulated tech debt).
- Portability beyond SQL Server 2025 + Windows Server (e.g., enabling Linux + PostgreSQL deployment for external groups while keeping SQL Server 2025 supported).
- **Dictionary-driven / data-driven design**: As much of the final project, code (models, schemas, validation, UI metadata/forms, SQL), and documentation as possible should flow from the canonical data dictionary (`schema_dictionary/`) rather than being hand-duplicated across layers. Reviewers should flag places where code/API/UI/docs drift from or duplicate the dictionary instead of deriving from it.

## Excluded from review
- Auxiliary/working/generated artifact directories and local files: `archive/`, `recordings/`, `site/`, `out/`, `bugs/`, `uploads/`, `.planning/`, `.tasks/`, `.wayfinder/`, `.dev_stack/`, `.claude/`, `.venv/`, caches (`.mypy_cache/`, `.pytest_cache/`, `.ruff_cache/`), and `modelEAU_Hedi_Latest260323.L5X`.
- Scope focuses on actual code and documentation source (`api/`, `app/`, `importer/`, `src/`, `schema_dictionary/`, `sql/`, `migrations/`, `scripts/`, `tools/`, `docs/`, `tests/`, Dockerfiles, compose files, CI workflows). Generated outputs (`sql_generation_scripts/`, `docs/reference/`) may be inspected for drift against source, not critiqued as hand-written code.

## Assumptions (made by the interviewer, not confirmed)
- Expected lifespan is multi-year (5+ years) across multiple adopting academic groups.
- Current scale is tens of users and millions of observation rows per instance, growing to tens of millions over two years.
- Real-time SCADA/PLC actuation and commercial multi-region SaaS hosting are non-goals.

## Review settings
- Profile: scientific
- Lenses: stack, architecture, data-model, science, tests, security, ux, docs
- Report language: en
- Tracker: modelEAU/open_dateaubase
- Reviewers may run code: yes, locally
- Test and mutation-testing time budget: 20 minutes
- Confidence threshold: 70
- Components in scope: all (on branch `stage`, HEAD `86a8a32`)
