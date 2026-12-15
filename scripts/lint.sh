#!/usr/bin/env bash
# Lint: Python (Ruff), shell scripts (ShellCheck), the GitHub Actions workflow
# (actionlint, which also runs ShellCheck on every `run:` block), and the
# repository checks (upload limits, dot files, YAML/JSON, links, wording, SVGs).
#
# Usage: bash scripts/lint.sh
# Needs: ruff (config/requirements.txt), shellcheck and actionlint
#        (bash scripts/install-tools.sh shellcheck actionlint).
set -euo pipefail
# shellcheck source=scripts/lib.sh
source "$(dirname "$0")/lib.sh"
need ruff "Run: pip install --require-hashes -r config/requirements.txt"
need shellcheck "Run: bash scripts/install-tools.sh shellcheck"
need actionlint "Run: bash scripts/install-tools.sh actionlint"

cd "$ROOT"
log "ruff check and ruff format --check"
ruff check .
ruff format --check .

log "shellcheck scripts/*.sh"
shellcheck --external-sources --source-path=SCRIPTDIR scripts/*.sh

log "actionlint"
actionlint -no-color .github/workflows/ci.yml

log "repository checks"
python3 scripts/check_files.py

result "Lint" PASS "ruff, shellcheck, actionlint, repository checks"
