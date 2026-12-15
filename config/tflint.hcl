# TFLint configuration. Not a dot file, so it survives a web upload; pass it
# explicitly: tflint --init --config "$PWD/config/tflint.hcl"
#             (cd infra && tflint --config "$PWD/../config/tflint.hcl")

# Built-in Terraform language rules. "all" includes naming conventions,
# documented variables and outputs, and standard module structure.
plugin "terraform" {
  enabled = true
  preset  = "all"
}

# Azure-specific rules: invalid VM sizes, regions and similar mistakes that
# `terraform validate` cannot catch.
plugin "azurerm" {
  enabled = true
  version = "0.33.0"
  source  = "github.com/terraform-linters/tflint-ruleset-azurerm"
}

# Not used: this sample is never applied by the repository, and deletes are
# exactly what the plan reviewer is there to point out (DELETE_DATA rule).
rule "azurerm_resources_missing_prevent_destroy" {
  enabled = false
}
