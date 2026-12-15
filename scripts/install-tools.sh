#!/usr/bin/env bash
# Install the pinned CI tools. Every binary download is checked against a
# SHA-256 written in this file, so a replaced release asset fails the install.
#
# Usage: bash scripts/install-tools.sh [terraform] [tflint] [actionlint] [shellcheck] [checkov]
#   terraform, tflint, actionlint, shellcheck -> $TOOLS_BIN (default .tools/bin), Linux x86_64
#   checkov -> into the active Python from config/ci-tools.txt (hash-locked)
# With no arguments, installs everything. The reviewer, the eval and the tests
# need only Python packages: pip install --require-hashes -r config/requirements.txt
set -euo pipefail
# shellcheck source=scripts/lib.sh
source "$(dirname "$0")/lib.sh"

TERRAFORM_VERSION="1.17.3"
TERRAFORM_SHA256="c020da3e2b9e6ab1484119034bfe4233aa2b1669fc10e2455edded020ccd0510"
TFLINT_VERSION="0.66.0"
TFLINT_SHA256="22be11cadc25cd02401e94c0ccc91aa63467debb8485c2a755d98f4c0a9d1e2e"
ACTIONLINT_VERSION="1.7.12"
ACTIONLINT_SHA256="8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8"
SHELLCHECK_VERSION="0.11.0"
SHELLCHECK_SHA256="8c3be12b05d5c177a04c29e3c78ce89ac86f1595681cab149b65b97c4e227198"

[ "$(uname -s)-$(uname -m)" = "Linux-x86_64" ] \
  || die "binary tools are pinned for Linux x86_64 only (found $(uname -s)-$(uname -m)). Use WSL, a Linux VM or GitHub Codespaces."

mkdir -p "$TOOLS_BIN"
TMP="$(mktemp -d)"
trap 'rm -rf "${TMP:?}"' EXIT

fetch() { # url sha256 dest
  curl -fsSL --retry 4 --retry-delay 5 --retry-all-errors -o "$3" "$1"
  echo "$2  $3" | sha256sum --check --strict --quiet \
    || die "checksum mismatch for $1"
}

install_terraform() {
  log "Terraform $TERRAFORM_VERSION"
  fetch "https://releases.hashicorp.com/terraform/${TERRAFORM_VERSION}/terraform_${TERRAFORM_VERSION}_linux_amd64.zip" \
    "$TERRAFORM_SHA256" "$TMP/terraform.zip"
  python3 -m zipfile -e "$TMP/terraform.zip" "$TMP/terraform-bin"
  install -m 0755 "$TMP/terraform-bin/terraform" "$TOOLS_BIN/terraform"
  terraform version | sed -n 1p
}

install_tflint() {
  log "TFLint $TFLINT_VERSION"
  fetch "https://github.com/terraform-linters/tflint/releases/download/v${TFLINT_VERSION}/tflint_linux_amd64.zip" \
    "$TFLINT_SHA256" "$TMP/tflint.zip"
  python3 -m zipfile -e "$TMP/tflint.zip" "$TMP/tflint-bin"
  install -m 0755 "$TMP/tflint-bin/tflint" "$TOOLS_BIN/tflint"
  tflint --version | sed -n 1p
}

install_actionlint() {
  log "actionlint $ACTIONLINT_VERSION"
  fetch "https://github.com/rhysd/actionlint/releases/download/v${ACTIONLINT_VERSION}/actionlint_${ACTIONLINT_VERSION}_linux_amd64.tar.gz" \
    "$ACTIONLINT_SHA256" "$TMP/actionlint.tar.gz"
  tar -xzf "$TMP/actionlint.tar.gz" -C "$TMP" actionlint
  install -m 0755 "$TMP/actionlint" "$TOOLS_BIN/actionlint"
  actionlint --version | sed -n 1p
}

install_shellcheck() {
  log "ShellCheck $SHELLCHECK_VERSION"
  fetch "https://github.com/koalaman/shellcheck/releases/download/v${SHELLCHECK_VERSION}/shellcheck-v${SHELLCHECK_VERSION}.linux.x86_64.tar.xz" \
    "$SHELLCHECK_SHA256" "$TMP/shellcheck.tar.xz"
  tar -xJf "$TMP/shellcheck.tar.xz" -C "$TMP" "shellcheck-v${SHELLCHECK_VERSION}/shellcheck"
  install -m 0755 "$TMP/shellcheck-v${SHELLCHECK_VERSION}/shellcheck" "$TOOLS_BIN/shellcheck"
  shellcheck --version | sed -n 2p
}

install_checkov() {
  log "Checkov (config/ci-tools.txt)"
  local py="${PYTHON:-python3}"
  "$py" -m pip install --disable-pip-version-check --quiet --require-hashes --no-deps -r "$ROOT/config/ci-tools.txt"
  checkov --version
}

tools=("$@")
[ ${#tools[@]} -gt 0 ] || tools=(terraform tflint actionlint shellcheck checkov)
for t in "${tools[@]}"; do
  case "$t" in
    terraform) install_terraform ;;
    tflint) install_tflint ;;
    actionlint) install_actionlint ;;
    shellcheck) install_shellcheck ;;
    checkov) install_checkov ;;
    *) die "unknown tool: $t" ;;
  esac
done

# Make the tools visible to later CI steps.
if [ -n "${GITHUB_PATH:-}" ]; then echo "$TOOLS_BIN" >> "$GITHUB_PATH"; fi
