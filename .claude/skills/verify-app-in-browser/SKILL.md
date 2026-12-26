---
name: verify-app-in-browser
description: "Protocol for running the open_datEAUbase stack and verifying the Streamlit app in a real browser. Use when asked to run the app, run the e2e/browser tests, smoke-test in a browser, or verify a UI change end-to-end. Covers bringing up MSSQL + demo seed + API + app, running Playwright (-m browser) tests, and driving the live app interactively with the Claude-in-Chrome tools. Triggers: run the app, browser test, e2e, smoke test, verify in browser, does it work in the browser, playwright."
---

# Verify the open_datEAUbase app in a browser

Protocol for running the stack and confirming the app works for real. Pair with
`write-streamlit-tests` (which tier to write) and `dateaubase-app-map` (the flows).

## Tier order — cheap to expensive

1. **Headless first (seconds, no stack):** `uv run pytest tests/app/ tests/unit/`.
   Catches logic/validation regressions before you pay for a browser.
2. **Bring the stack up** (below).
3. **Browser tests:** `uv run pytest tests/e2e/ -m browser`.
4. **Interactive verification** with Claude-in-Chrome when authoring/debugging a flow.

## Bring up the stack

`init.sql` (run by `db-init`) loads the schema and vocabulary only. The demo data
— a town's treatment plant, a wastewater surveillance campaign and a pilot plant, which
the browser tests rely on — is entered through the API by `python -m open_dateaubase.demo`,
which first sets the install up as organization `modelEAU`.

Use the helper:

```bash
scripts/dev_stack.sh up      # db + init.sql + api(8000) + demo data + app(8501), in containers
scripts/dev_stack.sh down    # stop them; the database volume stays
```

It builds the images from the checkout, so run `up` again after a change. Its `demo-loader`
service writes a service token to `uploads/.dev_service_token` for the app's dev auto-login.
Plain `docker compose up` has neither: only `docker-compose.dev.yml` adds them. To start on a
fresh database, with the docs and a sample import too:

```bash
export COMPOSE_FILE=docker-compose.yml:docker-compose.dev.yml
docker compose down -v && docker compose up --build -d
```

When `.env` sets other host ports, load it before the tests: `set -a; . ./.env; set +a`.

App: <http://localhost:8501>  ·  API docs: <http://localhost:8000/docs>

## Run the browser tests

```bash
uv run pytest tests/e2e/ -m browser
```

`tests/e2e/conftest.py` auto-skips (does not fail) when :8501 is unreachable, so this is
safe to leave in CI and safe to run before the stack is up. First run needs the browser
binary: `uv run playwright install chromium`.

## Interactive verification (Claude-in-Chrome)

When a flow is hard to assert blindly, drive the live app and look:

1. Load the chrome tools (`ToolSearch select:mcp__claude-in-chrome__tabs_context_mcp`
   then the navigate/computer/read tools as needed).
2. `tabs_create_mcp` → navigate to `http://localhost:8501`.
3. Walk a flow from `dateaubase-app-map` (e.g. Lab Ingest → series_picker cascade).
   Screenshot key states; use `gif_creator` for multi-step flows worth sharing.
4. `read_console_messages` (filter with a pattern) to catch JS / network / 401 errors.
5. Do **not** trigger native JS dialogs — they freeze the extension.

## On failure

Capture: a screenshot, the console output, and the API and app logs (`docker compose logs api app`). Hand the
bundle to the `diagnose` skill. Never report the change verified without a green run —
state plainly what passed, what failed, and what was skipped.
