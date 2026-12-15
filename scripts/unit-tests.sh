#!/usr/bin/env bash
# Unit tests: plan reading and redaction, the rules, the cost estimate, the
# prompt, the provider adapters (HTTP against a local server), the guardrail
# checks, the Markdown output and the PR comment script (GitHub API stub).
#
# Usage: bash scripts/unit-tests.sh [pytest args]
# Needs: pip install --require-hashes -r config/requirements.txt
set -euo pipefail
# shellcheck source=scripts/lib.sh
source "$(dirname "$0")/lib.sh"
need pytest "Run: pip install --require-hashes -r config/requirements.txt"

cd "$ROOT"
log "pytest"
set +e
python3 -m pytest --junitxml="$REPORT_DIR/pytest-junit.xml" "$@"
rc=$?
set -e
if [ "$rc" -eq 0 ]; then
  summary="$(python3 -c 'import sys, xml.etree.ElementTree as E
s = E.parse(sys.argv[1]).getroot().find("testsuite")
print(s.get("tests"), "tests,", s.get("failures"), "failures")' "$REPORT_DIR/pytest-junit.xml")"
  result "Unit tests" PASS "$summary"
else
  result "Unit tests" FAIL "pytest exit $rc; see the log above"
fi
exit "$rc"
