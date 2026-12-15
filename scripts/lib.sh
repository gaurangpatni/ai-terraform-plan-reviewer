# Shared helpers for the scripts in this folder. Sourced, not executed.
# shellcheck shell=bash

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REPORT_DIR="${REPORT_DIR:-reports}"
case "$REPORT_DIR" in /*) ;; *) REPORT_DIR="$ROOT/$REPORT_DIR" ;; esac
TOOLS_BIN="${TOOLS_BIN:-$ROOT/.tools/bin}"
export ROOT REPORT_DIR TOOLS_BIN
export PATH="$TOOLS_BIN:$PATH"
mkdir -p "$REPORT_DIR"

log() { printf '\n==> %s\n' "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 2; }

need() {
  command -v "$1" >/dev/null 2>&1 || die "$1 not found. ${2:-}"
}

# Result line, also added to the CI job summary when there is one.
result() {
  local check="$1" status="$2" detail="$3"
  printf '\n[%s] %s: %s\n' "$status" "$check" "$detail"
  if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
    printf -- '- **%s** %s: %s\n' "$status" "$check" "$detail" >> "$GITHUB_STEP_SUMMARY"
  fi
}
