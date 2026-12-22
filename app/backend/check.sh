#!/usr/bin/env bash
# Checks the backend. CI runs all checks; the commit hook runs `check.sh fast`.
set -euo pipefail
cd "$(dirname "$0")"

if [[ "${1:-}" == fast ]]; then
  # Rewrites files; the hook then stops the commit so that you can stage them.
  uv run --locked ruff format
  uv run --locked ruff check
  exit
fi

uv run --locked ruff format --check
uv run --locked ruff check
uv run --locked basedpyright
uv run --locked pytest --cov=todo_backend --cov-report=term-missing
uv run --locked scripts/generate_openapi.py --check
