# Migrate documentation toolchain from Material for MkDocs to Zensical

## Status

accepted

## Context

The documentation site (`mkdocs.yml`, `[dependency-groups].docs` in `pyproject.toml`) is built with MkDocs 1.x (`mkdocs>=1.6.1,<2.0`) and Material for MkDocs (`mkdocs-material>=9.6.22`), deployed to GitHub Pages (`.github/workflows/deploy-docs.yml`) and built statically during on-premise deployments (`scripts/deploy/Deploy-OpenDateaubase.ps1`).

Two upstream changes make the current stack unsustainable past spring 2027:

1. **Material for MkDocs entered maintenance mode in November 2025 with End-of-Life (EOL) on 2027-05-05.** Its maintainers (Squidfunk) are focusing active development on **Zensical**, a drop-in successor designed around the Material visual design and configuration model.
2. **MkDocs 2.0 breaks compatibility with MkDocs 1.x plugins and themes.** `pyproject.toml` already caps `mkdocs<2.0` to avoid breakage, which pins the docs stack to an unmaintained major branch once Material reaches EOL.

Before committing to a cutover, every MkDocs plugin, extension, and hook currently used in this repository was audited against actual file usage.

## Decision

**Migrate the documentation site from Material for MkDocs to Zensical ahead of the 2027-05-05 EOL, after decoupling all schema, OpenAPI, and sample-query generation into a standalone pre-build CLI.**

The site stays static HTML deployed identically by GitHub Pages and `Deploy-OpenDateaubase.ps1`, and preserves the existing Diátaxis structure, visual navigation (`navigation.sections`, `navigation.expand`, `toc.integrate`), and strict broken-link gating in CI.

## Plugin, Extension, and Hook Parity Audit

Every dependency in `[dependency-groups].docs` and every plugin/hook in `mkdocs.yml` was traced to its concrete call sites:

| Component | Current usage in repo | Zensical parity & migration plan |
| --- | --- | --- |
| `docs/hooks/call_orchestrator.py` (`on_pre_build`) | Generates `docs/reference/{schema,tables,views,valuesets,erd,inserting_data}.md` and `docs/assets/erd_interactive.html` from `schema_dictionary/` via `generate_all_from_yaml`; exports FastAPI `docs/reference/api/openapi.json`; copies `erd_interactive.html` via `mkdocs_gen_files`. Overlaps with `scripts/orchestrate_docs.py`. | **Decouple into a standalone pre-build CLI** (e.g. `uv run python scripts/build_docs_artifacts.py`, unifying `call_orchestrator.py` and `scripts/orchestrate_docs.py`). CI, `deploy-docs.yml`, and `Deploy-OpenDateaubase.ps1` run the generator step before `zensical build`. Removes all dependence on MkDocs' Python hook lifecycle. |
| `mkdocs-gen-files>=0.5.0` | **Not enabled** in `mkdocs.yml` `plugins:`. Imported lazily only inside `docs/hooks/call_orchestrator.py` and `scripts/orchestrate_docs.py` to copy `docs/assets/erd_interactive.html` into virtual path `assets/erd_interactive.html` — a redundant copy because `docs/assets/erd_interactive.html` is already written inside `docs/`. | **Drop completely.** Once the pre-build CLI writes `docs/assets/erd_interactive.html` directly before the static build, `mkdocs-gen-files` serves no purpose. |
| `markdown-exec>=1.12.1` | Used in **one file only**: `docs/reference/sample_data.md` (36 `python exec="true" session="bq"` blocks importing `docs/hooks/bq_runner.py` to run live MSSQL queries against `dbo.*` or emit a static fallback notice when `pyodbc` or the DB container is unavailable). | **Replace with pre-build Markdown generation.** Move the `bq_runner.py` query rendering into the standalone pre-build CLI (taking a source template for `sample_data.md` and writing the rendered Markdown with live tables when `--live-db` / a reachable DB is present, or the same fallback notice in CI). Eliminates build-time arbitrary code execution inside the Markdown engine. |
| `mkdocs-swagger-ui-tag>=0.8.0` | Used in **one file only**: `docs/reference/api/index.md` via `<swagger-ui src="openapi.json"/>` (`docExpansion: list`, `filter: true`, `tryItOutEnabled: false`, `validatorUrl: none`). | **Native module if available, else vendored Swagger UI.** At the Q1 2027 parity checkpoint, adopt Zensical's native OpenAPI/Swagger support if GA with equivalent read-only configuration. Otherwise, vendor pinned Apache-2.0 Swagger UI dist assets (`swagger-ui-bundle.js`, `swagger-ui.css`) under `docs/assets/swagger-ui/` (matching the app's zero-CDN vendoring discipline for `uPlot` and fonts) and mount against `./openapi.json` with `docExpansion: "list"`, `filter: true`, `supportedSubmitMethods: []`, and `validatorUrl: null`. |
| `pymdown-extensions` (`admonition`, `codehilite`, `tables`, `toc`, `pymdownx.superfences`) & `search` | Standard admonitions, fenced code blocks, Markdown tables, heading permalinks, and client-side search across `docs/`. | **First-class Zensical built-ins.** Verified directly against existing pages during the parity spike. |

## Milestones

All dates leave a full month of stabilization buffer before the **2027-05-05** Material for MkDocs EOL:

1. **2027-01-15 — Pre-build CLI decoupling (still on MkDocs):**
   - Consolidate `docs/hooks/call_orchestrator.py` and `scripts/orchestrate_docs.py` into a standalone pre-build command that generates schema reference Markdown, `docs/assets/erd_interactive.html`, `docs/reference/api/openapi.json`, and `docs/reference/sample_data.md`.
   - Remove `mkdocs-gen-files`, `markdown-exec`, and the `hooks:` entry from `mkdocs.yml`.
   - Update `.github/workflows/ci.yml`, `.github/workflows/deploy-docs.yml`, and `scripts/deploy/Deploy-OpenDateaubase.ps1` to run the pre-build CLI followed by `mkdocs build --strict`.
2. **2027-02-05 — Zensical parity spike & Swagger UI selection:**
   - Add a branch-level `zensical.toml` mirroring `mkdocs.yml` navigation, theme settings, and Markdown extensions.
   - Verify rendering of all Diátaxis sections, `docs/assets/erd_interactive.html`, client-side search, and `docs/reference/api/index.md` (deciding between Zensical native OpenAPI support and vendored Swagger UI dist assets).
   - Confirm strict broken-link detection matches `mkdocs build --strict`.
3. **2027-03-05 — Cutover PR (`mkdocs.yml` -> `zensical.toml`):**
   - Replace `mkdocs`, `mkdocs-material`, and `mkdocs-swagger-ui-tag` in `[dependency-groups].docs` with `zensical`.
   - Switch CI, GitHub Pages deploy, `scripts/deploy/Deploy-OpenDateaubase.ps1`, and `docs/contributing/docs.md` to the Zensical build and preview commands.
4. **2027-03-19 — Production & Pages verification:**
   - Verify live GitHub Pages (`https://modeleau.github.io/open_dateaubase/`) and an on-premise Windows proxy deployment at `/docs/` (checking relative asset paths, interactive ERD, and API docs).
   - Remove any temporary MkDocs compatibility files.
5. **2027-04-02 to 2027-05-05 — Stabilization buffer (33 days pre-EOL):**
   - Monitor doc builds across releases and resolve any search, anchor, or styling regressions before Material for MkDocs reaches EOL on **2027-05-05**.

## Consequences

- **Cleaner build architecture:** Decoupling artifact generation from the static site generator fixes the long-standing watcher loop noted in `scripts/deploy/Deploy-OpenDateaubase.ps1` (where `on_pre_build` wrote back into `docs/` during builds) and makes doc generation testable independently of the site generator.
- **Zero MkDocs 1.x plugin lock-in:** Dropping `mkdocs-gen-files`, `markdown-exec`, and `mkdocs-swagger-ui-tag` reduces `[dependency-groups].docs` to Zensical plus standard schema-generation dependencies already in the repo.
- **Offline / self-hosted reliability:** Vendoring Swagger UI (if needed) keeps on-premise `/docs/` deployments free of third-party CDN dependencies, matching `DESIGN.md`.
- **Two-step local build:** Contributors run the pre-build generator once after schema/API changes (wrapped in a single helper command documented in `docs/contributing/docs.md`) rather than relying on an implicit MkDocs hook.

## Risks and Rollback Criteria

- **Risk — Zensical strict link checking or theme feature gap at 2027-02-05:** If Zensical lacks a strict broken-link flag or cannot render an existing Markdown construct cleanly, hold the cutover PR, keep the decoupled pre-build CLI in place, and re-evaluate in two weeks. Because Milestone 1 is generator-agnostic, it remains valuable regardless of cutover timing.
- **Risk — Broken `/docs/` relative URLs behind the on-premise reverse proxy:** `Deploy-OpenDateaubase.ps1` serves static files under a `/docs/` subpath. Test with a subpath fixture before merging Milestone 3; if relative links to `openapi.json` or `erd_interactive.html` fail on subpath hosting, block cutover until resolved.
- **Rollback criteria:** Revert the Milestone 3 cutover commit (`mkdocs.yml` + pinned `mkdocs>=1.6.1,<2.0` / `mkdocs-material>=9.6.22`) if GitHub Pages fails to publish, search breaks, or `docs/reference/api/index.md` fails to load `openapi.json` after deployment. If Zensical is still blocked past **2027-04-01**, trigger the fallback plan: keep the standalone pre-build CLI and evaluate **Starlight** (Astro) or **Sphinx + Furo** on the already-decoupled Markdown artifacts before the 2027-05-05 EOL.

## Alternatives Rejected

- **Stay on pinned MkDocs 1.6 + Material 9.x past 2027-05-05:** Accumulates unpatched frontend/Python security advisories and blocks future Python runtime upgrades once MkDocs 1.x stops tracking upstream packaging changes.
- **Wait for MkDocs 2.0:** MkDocs 2.0 breaks the 1.x plugin/theme API anyway and does not carry Material for MkDocs forward; migrating twice adds churn with no benefit.
- **Rewrite documentation into Sphinx/reStructuredText now:** All handwritten tutorials, how-tos, ADRs, and generated schema reference files are already GitHub-Flavored Markdown with Material admonitions. Zensical preserves that investment with minimal churn; Sphinx remains a clean fallback only if Zensical misses the 2027-04-01 gate.
