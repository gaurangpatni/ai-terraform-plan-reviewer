# Plan-time tests of the sample workload with a mocked azurerm provider: no
# Azure login. They pin the safe defaults that the scenarios in
# examples/changes/ undo, so the "before" side of every fixture is known-good.
# IDs are mocked in their real format because the provider parses them at plan.

mock_provider "azurerm" {
  mock_data "azurerm_client_config" {
    defaults = {
      tenant_id       = "11111111-1111-1111-1111-111111111111"
      subscription_id = "00000000-0000-0000-0000-000000000000"
      object_id       = "33333333-3333-3333-3333-333333333333"
    }
  }
  mock_resource "azurerm_resource_group" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-fleetops-prod-gwc"
    }
  }
  mock_resource "azurerm_subnet" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-fleetops-prod-gwc/providers/Microsoft.Network/virtualNetworks/vnet-test/subnets/snet-test"
    }
  }
  mock_resource "azurerm_network_security_group" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-fleetops-prod-gwc/providers/Microsoft.Network/networkSecurityGroups/nsg-test"
    }
  }
  mock_resource "azurerm_service_plan" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-fleetops-prod-gwc/providers/Microsoft.Web/serverFarms/asp-test"
    }
  }
  mock_resource "azurerm_linux_web_app" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-fleetops-prod-gwc/providers/Microsoft.Web/sites/app-test"
    }
  }
  mock_resource "azurerm_storage_account" {
    defaults = {
      id                    = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-fleetops-prod-gwc/providers/Microsoft.Storage/storageAccounts/sttest"
      primary_blob_endpoint = "https://sttest.blob.core.windows.net/"
    }
  }
  mock_resource "azurerm_key_vault" {
    defaults = {
      id        = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-fleetops-prod-gwc/providers/Microsoft.KeyVault/vaults/kv-test"
      vault_uri = "https://kv-test.vault.azure.net/"
    }
  }
  mock_resource "azurerm_log_analytics_workspace" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-fleetops-prod-gwc/providers/Microsoft.OperationalInsights/workspaces/log-test"
    }
  }
}

variables {
  signing_key = "test-only-not-a-secret"
}

run "storage_is_closed_by_default" {
  command = plan

  assert {
    condition     = azurerm_storage_account.recordings.network_rules[0].default_action == "Deny"
    error_message = "The recordings account must deny by default."
  }
  assert {
    condition     = azurerm_storage_account.recordings.allow_nested_items_to_be_public == false
    error_message = "Containers must not be able to become public."
  }
  assert {
    condition     = azurerm_storage_account.recordings.shared_access_key_enabled == false
    error_message = "Shared keys must stay off; the portal uses its managed identity."
  }
  assert {
    condition     = azurerm_storage_container.recordings.container_access_type == "private"
    error_message = "The recordings container must be private."
  }
  assert {
    condition     = azurerm_storage_account.recordings.min_tls_version == "TLS1_2"
    error_message = "TLS 1.2 minimum."
  }
}

run "key_vault_is_closed_and_recoverable" {
  command = plan

  assert {
    condition     = azurerm_key_vault.main.network_acls[0].default_action == "Deny"
    error_message = "Key Vault must deny by default."
  }
  assert {
    condition     = azurerm_key_vault.main.purge_protection_enabled && azurerm_key_vault.main.rbac_authorization_enabled
    error_message = "Purge protection and RBAC must be on."
  }
}

run "portal_is_https_only_and_restricted" {
  command = plan

  assert {
    condition     = azurerm_linux_web_app.portal.https_only
    error_message = "The portal must be HTTPS-only."
  }
  assert {
    condition     = azurerm_linux_web_app.portal.site_config[0].ip_restriction_default_action == "Deny"
    error_message = "Only the office VPN ranges may reach the portal."
  }
  assert {
    condition     = length(azurerm_linux_web_app.portal.site_config[0].ip_restriction) == length(var.operator_ip_ranges)
    error_message = "One access rule per office VPN range."
  }
}

run "ssh_only_from_the_vpn" {
  command = plan

  assert {
    condition     = toset(azurerm_network_security_rule.tools_ssh_from_vpn.source_address_prefixes) == toset(var.operator_ip_ranges)
    error_message = "SSH must be limited to the office VPN ranges."
  }
  assert {
    condition     = !contains(var.operator_ip_ranges, "0.0.0.0/0")
    error_message = "The VPN ranges must not include the whole internet."
  }
}

run "least_privilege_roles" {
  command = plan

  assert {
    condition     = azurerm_role_assignment.portal_recordings.role_definition_name == "Storage Blob Data Contributor"
    error_message = "The portal gets data access on the account only."
  }
  assert {
    condition     = azurerm_role_assignment.portal_secrets.role_definition_name == "Key Vault Secrets User"
    error_message = "The portal can read secrets, not manage them."
  }
}

run "at_least_two_instances" {
  command = plan

  variables {
    app_worker_count = 1
  }

  expect_failures = [var.app_worker_count]
}
