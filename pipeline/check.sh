#!/usr/bin/env bash
# Checks the pipeline's own scripts. CI runs all checks; the commit hook runs `check.sh fast`.
# The scripts need only Python. The checkers come through uvx, which runs them without installing anything.
set -euo pipefail
cd "$(dirname "$0")"

ruff=(uvx ruff@0.17.8)

if [[ "${1:-}" == fast ]]; then
  # Rewrites files; the hook then stops the commit so that you can stage them.
  "${ruff[@]}" format
  "${ruff[@]}" check
  exit
fi

"${ruff[@]}" format --check
"${ruff[@]}" check
uvx basedpyright@1.40.2
