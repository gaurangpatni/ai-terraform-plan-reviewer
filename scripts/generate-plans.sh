#!/usr/bin/env bash
# Regenerate the plan fixtures in examples/plans/ from infra/ and
# examples/changes/, with Terraform or OpenTofu and no Azure subscription.
# Run on a laptop when infra/ or a scenario changes; CI does not run it
# (it validates the same configurations in scripts/gate-iac.sh instead).
#
# Usage: bash scripts/generate-plans.sh [scenario ...]
#   TERRAFORM=tofu   use OpenTofu (the committed fixtures were made this way)
#   TF_CLI_CONFIG_FILE=...  optional, e.g. a provider mirror when the registry
#                    is not reachable
#
# How (details in examples/README.md):
#   1. scripts/plan_fixtures.py stub: local stand-ins for the managed-identity
#      token endpoint and for management.azure.com, so the azurerm provider
#      starts without credentials. Nothing is created; other calls get 404.
#   2. Plan infra/ from nothing, build a state from that plan with fake
#      IDs, and re-plan until the plan against that state shows no changes.
#   3. Per scenario: infra/ + examples/changes/<scenario>*.tf, plan against
#      that state with -refresh=false, `show -json` into examples/plans/.
set -euo pipefail
# shellcheck source=scripts/lib.sh
source "$(dirname "$0")/lib.sh"
TF="${TERRAFORM:-terraform}"
need "$TF" "Install Terraform or OpenTofu, or set TERRAFORM=tofu"
need openssl "The stub needs openssl to make its certificate"

work="$(mktemp -d)"
stub_pid=""
cleanup() {
  if [ -n "$stub_pid" ]; then kill "$stub_pid" 2>/dev/null || true; fi
  rm -rf "${work:?}"
}
trap cleanup EXIT

python3 "$ROOT/scripts/plan_fixtures.py" stub "$work/stub" > "$work/stub.out" 2>&1 &
stub_pid=$!
for _ in $(seq 1 50); do
  grep -q "stub listening" "$work/stub.out" 2>/dev/null && break
  sleep 0.2
done
grep -q "stub listening" "$work/stub.out" || die "stub did not start: $(cat "$work/stub.out")"

export ARM_SUBSCRIPTION_ID="00000000-0000-0000-0000-000000000000"
export ARM_TENANT_ID="11111111-1111-1111-1111-111111111111"
export ARM_USE_MSI=true ARM_MSI_ENDPOINT="http://127.0.0.1:8765/metadata/identity/oauth2/token"
export HTTPS_PROXY="http://127.0.0.1:8766" https_proxy="http://127.0.0.1:8766"
export NO_PROXY="127.0.0.1,localhost" no_proxy="127.0.0.1,localhost"
export SSL_CERT_FILE="$work/stub/stub.crt"
export TF_IN_AUTOMATION=1 TF_INPUT=0

plan_json() { # dir out.json
  "$TF" -chdir="$1" plan -refresh=false -input=false -no-color -out=tfplan > "$1/plan.log" \
    || { cat "$1/plan.log"; die "plan failed in $1"; }
  "$TF" -chdir="$1" show -json tfplan > "$2"
}

log "base: plan from nothing, then a state that matches it"
base="$work/base"
cp -r "$ROOT/infra" "$base"
rm -rf "$base/.terraform" "$base/tests"
# The only input without a default. A fixture value, not a secret: the tests
# check that it never appears in a review.
echo 'signing_key = "fixture-signing-key-base-0001"' > "$base/fixture.auto.tfvars"
"$TF" -chdir="$base" init -backend=false -input=false -no-color > /dev/null
"$TF" -chdir="$base" providers schema -json > "$work/schema.json"
plan_json "$base" "$work/create.json"
python3 "$ROOT/scripts/plan_fixtures.py" state "$work/create.json" "$work/schema.json" "$base/terraform.tfstate"
for i in 1 2 3 4; do
  plan_json "$base" "$work/iter.json"
  if python3 -c 'import json, sys
d = json.load(open(sys.argv[1]))
sys.exit(0 if all(r["change"]["actions"] == ["no-op"] for r in d["resource_changes"]) else 1)' "$work/iter.json"; then
    echo "state matches the configuration after $i plan(s)"
    break
  fi
  [ "$i" -lt 4 ] || die "the synthesized state did not converge"
  python3 "$ROOT/scripts/plan_fixtures.py" state "$work/iter.json" - "$base/terraform.tfstate" --merge "$work/iter.json"
done

scenarios=("$@")
if [ ${#scenarios[@]} -eq 0 ]; then
  scenarios=(no-change)
  for f in "$ROOT"/examples/changes/*.tf; do
    n="$(basename "$f" .tf)"
    scenarios+=("${n%_override}")
  done
fi

mkdir -p "$ROOT/examples/plans"
for s in "${scenarios[@]}"; do
  log "scenario: $s"
  dir="$work/$s"
  cp -r "$base" "$dir"
  found=0
  for f in "$ROOT/examples/changes/$s.tf" "$ROOT/examples/changes/${s}_override.tf"; do
    if [ -f "$f" ]; then cp "$f" "$dir/" && found=1; fi
  done
  [ "$found" = 1 ] || [ "$s" = "no-change" ] || die "no examples/changes/$s.tf or ${s}_override.tf"
  plan_json "$dir" "$work/$s.json"
  # Re-indented for readable diffs; the content is exactly what `show -json` wrote.
  python3 -c 'import json, sys
d = json.load(open(sys.argv[1]))
open(sys.argv[2], "w").write(json.dumps(d, indent=1, sort_keys=False) + "\n")
print(sys.argv[2], len(d["resource_changes"]), "resource changes,",
      sum(r["change"]["actions"] != ["no-op"] for r in d["resource_changes"]), "not no-op")' \
    "$work/$s.json" "$ROOT/examples/plans/$s.json"
done

if grep -v -e "CONNECT management.azure.com" -e "/providers?" -e "/metadata/" "$work/stub/stub.log"; then
  die "the provider made calls the stub does not answer (above)"
fi
result "Plan fixtures" PASS "${#scenarios[@]} plans written to examples/plans/ with $("$TF" version | head -n 1)"
