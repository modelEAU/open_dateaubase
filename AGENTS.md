# AGENTS.md

This project follows a phased migration plan for the open_datEAUbase 
database schema. Before implementing any phase:

1. Read the relevant phase section in full
2. Run existing tests to establish a green baseline
3. Implement changes incrementally (one task at a time)
4. Run tests after each task without explicit approval
6. Migration scripts (and rollback scripts) are only required between
   explicitly tagged releases (e.g., v2.0 -> v2.1). During pre-release
   development, correct the YAML schema dictionary instead — the DDL is
   regenerated from it. Do NOT write migration scripts for in-progress work.
   Every tagged release needs both a migration and a rollback under
   `migrations/`, registered in `scripts/deploy/Run-Migrations.ps1`. Draft them
   with `python -m tools.schema_migrate --from-dir <old tables> --to-dir
   schema_dictionary/tables ...`, then add the data steps by hand. Row-level
   security filters sysadmin too: backfill organization-owned tables before the
   security policy exists, or with it switched OFF inside the migration's
   transaction.
7. Every new table or column must have a dictionary entry (YAML)

## Branches

- `stage` is the trunk. Branch from it and open pull requests against it. `main` is behind and only moves on release.

## Commands
- **Install**: `uv sync --frozen --all-extras`
- **Fast checks (what CI's unit job runs)**: `uv run pytest -m "not db and not tenancy and not browser" --strict-markers -q`
- **Lint and types**: `uv run ruff check .` and `uv run pyright`
- **Schema dictionary**: `uv run python -m tools.schema_migrate --validate schema_dictionary/tables`
- **Test single**: `uv run pytest path/to/test_file.py::TestClass::test_name`
- **DB, tenancy and browser suites** need SQL Server and a browser; they run in CI (`.github/workflows/ci.yml`), not in an agent sandbox.
- **Build docs**: `uv run mkdocs build`

## Code Style
- **Python**: 3.12+, use `uv` for dependency management
- **Imports**: Group stdlib, third-party, local imports; use `from pathlib import Path` for paths
- **Types**: Full type hints required, use Pydantic models with discriminated unions
- **Naming**: 
  - Classes: PascalCase
  - Functions/variables: snake_case
  - Constants: UPPER_SNAKE_CASE
  - Keys: end with `_ID`, tables: lowercase_with_underscores, value sets: end with `_set`
- **Error handling**: Use Pydantic validators, raise ValueError with descriptive messages
- **Models**: Use frozen ConfigDict for immutable data, populate_by_name for alias support

AVOID LITTERING THE CODEBASE WITH REFERENCES TO ISSUES, PRDs, PAST CODEBASE STATE AND OLD BUGS. AVOID PRD-NATIVE LINGO. LEAVE THE STRATEGY AND RESONING OUT OF THE CODEBASE.

YOU SHOULD CARE ABOUT THE CODEBASE

## The data model comes first
This project records the state of knowledge in a scientific discipline; it is not a
product that ships quick patches to stay running. Inconsistencies and modelling
mismatches are first-class findings: fixing them moves the discipline forward.
A hacky project serves no one.

Before calling any change done:
- **Repeat it.** Every write path: what happens on the 2nd, 10th, 1000th call?
  Duplicates of one real-world thing are a bug.
- **Name it truthfully.** Never file data under the "closest existing" category,
  placeholder row or relaxed meaning. If the model can't say it, change the model
  (YAML, plus a migration once released).
- **Constrain it in the database.** Uniqueness, required links and valid states belong
  in constraints, not only in app code.
- **No deferred risks.** A known defect is fixed in the same change, or raised to the
  user as a decision. It is never listed as a "residual risk" and moved past.
- Simplicity means less code, never a shortcut in the data model.

## Agent skills

### Issue tracker

Issues and wayfinder maps live in this repo's GitHub Issues. See `docs/agents/issue-tracker.md`.

### Triage labels

Default triage roles plus `tonight` and `agent-working` for the night shift. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context; the glossary is `CONTEXT.md` and ADRs live in `docs/adr/`. See `docs/agents/domain.md`.

## Night shift

Unattended runs follow `.claude/skills/night-shift/SKILL.md` and work through the `orchestrate` skill, with the `scout` (Haiku), `implementer` (Sonnet) and `verifier` (Haiku) subagents in `.claude/agents/`. They open pull requests and never merge: every PR waits for JD's review.
