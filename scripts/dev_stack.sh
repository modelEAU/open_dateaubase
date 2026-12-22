#!/usr/bin/env bash
# dev_stack.sh — bring the development stack up/down for browser (e2e) testing.
#
#   scripts/dev_stack.sh up     # database, API, demo data and app, built from this checkout
#   scripts/dev_stack.sh down   # stop and remove the containers; the database volume stays
#
# The app signs every visitor in and holds the TEST_-prefixed rows the browser
# tests exercise. Host ports come from .env (see .env.stack.example).
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

compose() { docker compose -f docker-compose.yml -f docker-compose.dev.yml "$@"; }

# A new checkout gets a .env.docker with random passwords.
create_env() {
  local line
  (
    umask 077
    while IFS= read -r line; do
      case "$line" in
        *=CHANGE_ME*) echo "${line%%=*}=Dev-$(openssl rand -hex 24)" ;;
        *) echo "$line" ;;
      esac
    done < .env.docker.example > .env.docker
  )
  echo "==> Created .env.docker with random passwords"
}

up() {
  [[ -f .env.docker ]] || create_env
  if ! compose up --build --wait app; then
    compose ps --all
    compose logs --tail 30 db-init api demo-loader app
    echo "The stack did not start. Fix the cause above, or run '$0 down'." >&2
    return 1
  fi
  echo "Stack up: app http://$(compose port app 8501)  ·  API http://$(compose port api 8000)/docs"
}

case "${1:-}" in
  up)   up ;;
  down) compose down ;;
  *)    echo "usage: $0 {up|down}" >&2; exit 2 ;;
esac
