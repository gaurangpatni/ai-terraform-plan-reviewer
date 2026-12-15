#!/usr/bin/env bash
# Infrastructure checks for the sample Terraform. No Azure login needed.
#
# Usage: bash scripts/gate-iac.sh
#   1. terraform fmt -check (infra/ and examples/changes/)
#   2. init -backend=false, validate, and terraform test (mocked provider) in infra/
#   3. every scenario in examples/changes/ is valid Terraform when added to
#      infra/, so each plan fixture traces back to code that validates
#   4. TFLint with config/tflint.hcl (terraform "all" preset + azurerm ruleset)
#   5. Checkov with config/checkov.yaml; a failed check or a file Checkov
#      cannot parse fails the job (examples/changes/ is skipped: those are
#      deliberately risky changes)
# TERRAFORM=tofu runs the same steps with OpenTofu.
set -euo pipefail
# shellcheck source=scripts/lib.sh
source "$(dirname "$0")/lib.sh"
TF="${TERRAFORM:-terraform}"
need "$TF" "Run: bash scripts/install-tools.sh terraform"
need tflint "Run: bash scripts/install-tools.sh tflint"
need checkov "Run: bash scripts/install-tools.sh checkov"
export TF_IN_AUTOMATION=1 TF_INPUT=0
# One provider download for infra/ and every scenario copy.
export TF_PLUGIN_CACHE_DIR="${TF_PLUGIN_CACHE_DIR:-$TOOLS_BIN/../plugin-cache}"
mkdir -p "$TF_PLUGIN_CACHE_DIR"

cd "$ROOT"
log "$TF fmt -check"
"$TF" fmt -check -recursive -diff infra
"$TF" fmt -check -diff examples/changes

log "$TF init + validate + test: infra"
"$TF" -chdir=infra init -backend=false -input=false -no-color > /dev/null
"$TF" -chdir=infra validate -no-color
"$TF" -chdir=infra test -no-color

log "scenarios are valid Terraform when added to infra/"
work="$(mktemp -d)"
trap 'rm -rf "${work:?}"' EXIT
count=0
for change in examples/changes/*.tf; do
  name="$(basename "$change" .tf)"
  mkdir -p "$work/$name"
  tar -c --exclude=.terraform --exclude=tests -C infra . | tar -x -C "$work/$name"
  cp "$change" "$work/$name/"
  "$TF" -chdir="$work/$name" init -backend=false -input=false -no-color > /dev/null
  "$TF" -chdir="$work/$name" validate -no-color > /dev/null
  echo "  ${name%_override}: valid"
  count=$((count + 1))
done

log "TFLint"
tflint --init --config "$ROOT/config/tflint.hcl"
(cd infra && tflint --config "$ROOT/config/tflint.hcl" --format compact)

log "Checkov"
set +e
CKV_PARSE_ERROR_FAIL=true checkov --directory "$ROOT" --config-file "$ROOT/config/checkov.yaml" \
  --output cli --output junitxml --output-file-path "console,$REPORT_DIR/checkov-junit.xml" 2>&1 \
  | tee "$REPORT_DIR/checkov.log"
rc=${PIPESTATUS[0]}
set -e
[ "$rc" -eq 0 ] || { result "IaC (Checkov)" FAIL "failed checks or parsing errors; see checkov.log"; exit "$rc"; }

result "Infrastructure" PASS "fmt, validate, terraform test, $count scenarios valid, TFLint and Checkov passed"
