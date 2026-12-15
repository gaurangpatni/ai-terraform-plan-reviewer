# Fleet operations portal (sample workload for the plan reviewer).
#
#   rg-fleetops-prod-gwc
#   ├── network.tf    VNet, app subnet (VNet integration), tools subnet + NSG
#   ├── app.tf        App Service plan (P0v3, 2 instances) + Linux web app
#   ├── storage.tf    drive-recording storage: firewall default deny, no shared keys
#   ├── keyvault.tf   Key Vault (RBAC, purge protection) + link-signing secret
#   └── main.tf       resource group, Log Analytics, role assignments
#
# The plan fixtures in examples/plans/ are plans of this code plus one change
# from examples/changes/ each (scripts/generate-plans.sh).

data "azurerm_client_config" "current" {}

locals {
  name_prefix = "fleetops-${var.environment}-${var.location_short}"

  tags = {
    workload      = "fleet-ops-portal"
    environment   = var.environment
    owner         = var.owner
    "cost-center" = var.cost_center
    "managed-by"  = "terraform"
    "data-class"  = "personal-data"
  }
}

resource "azurerm_resource_group" "main" {
  name     = "rg-${local.name_prefix}"
  location = var.location
  tags     = local.tags
}

resource "azurerm_log_analytics_workspace" "main" {
  name                = "log-${local.name_prefix}"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  sku                 = "PerGB2018"
  retention_in_days   = 90
  daily_quota_gb      = 2
  tags                = local.tags
}

# The portal reads and writes recordings and reads the signing key with its
# own managed identity; no keys or connection strings in app settings.
resource "azurerm_role_assignment" "portal_recordings" {
  scope                = azurerm_storage_account.recordings.id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = azurerm_linux_web_app.portal.identity[0].principal_id
}

resource "azurerm_role_assignment" "portal_secrets" {
  scope                = azurerm_key_vault.main.id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = azurerm_linux_web_app.portal.identity[0].principal_id
}
