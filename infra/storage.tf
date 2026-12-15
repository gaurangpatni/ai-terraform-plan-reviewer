# Short drive-recording clips attached to disengagement reports. Camera frames
# can show faces and licence plates: personal data under GDPR. Reached only by
# the portal's managed identity (subnet service endpoint) and from the office
# VPN ranges; no shared keys, no anonymous access.
resource "azurerm_storage_account" "recordings" {
  #checkov:skip=CKV_AZURE_59:Firewall mode: public endpoint on, default action Deny, only the app subnet and the office VPN ranges allowed.
  #checkov:skip=CKV2_AZURE_1:Microsoft-managed keys plus infrastructure encryption; customer-managed keys are a next step (README).
  #checkov:skip=CKV2_AZURE_33:Service endpoint and firewall instead of a private endpoint in this sample.
  #checkov:skip=CKV_AZURE_33:No queues in this account; queue logging does not apply.
  name                              = "stfleetrec${var.environment}${var.location_short}"
  resource_group_name               = azurerm_resource_group.main.name
  location                          = azurerm_resource_group.main.location
  account_kind                      = "StorageV2"
  account_tier                      = "Standard"
  account_replication_type          = "GZRS"
  min_tls_version                   = "TLS1_2"
  https_traffic_only_enabled        = true
  public_network_access_enabled     = true
  allow_nested_items_to_be_public   = false
  shared_access_key_enabled         = false
  default_to_oauth_authentication   = true
  local_user_enabled                = false
  infrastructure_encryption_enabled = true
  tags                              = local.tags

  blob_properties {
    versioning_enabled = true

    delete_retention_policy {
      days = var.recordings_retention_days
    }

    container_delete_retention_policy {
      days = var.recordings_retention_days
    }
  }

  sas_policy {
    expiration_period = "00.01:00:00"
  }

  network_rules {
    default_action             = "Deny"
    bypass                     = ["AzureServices"]
    ip_rules                   = [for r in var.operator_ip_ranges : replace(r, "/32", "")]
    virtual_network_subnet_ids = [azurerm_subnet.app.id]
  }
}

resource "azurerm_storage_container" "recordings" {
  #checkov:skip=CKV2_AZURE_21:Blob read logging is enabled through the diagnostic setting on blobServices below.
  name                  = "recordings"
  storage_account_id    = azurerm_storage_account.recordings.id
  container_access_type = "private"
}

resource "azurerm_monitor_diagnostic_setting" "recordings_blob" {
  name                       = "to-log-analytics"
  target_resource_id         = "${azurerm_storage_account.recordings.id}/blobServices/default"
  log_analytics_workspace_id = azurerm_log_analytics_workspace.main.id

  enabled_log {
    category = "StorageRead"
  }

  enabled_log {
    category = "StorageWrite"
  }

  enabled_log {
    category = "StorageDelete"
  }

  enabled_metric {
    category = "Transaction"
  }
}
