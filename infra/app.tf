resource "azurerm_service_plan" "main" {
  name                   = "asp-${local.name_prefix}"
  resource_group_name    = azurerm_resource_group.main.name
  location               = azurerm_resource_group.main.location
  os_type                = "Linux"
  sku_name               = "P0v3"
  worker_count           = var.app_worker_count
  zone_balancing_enabled = true
  tags                   = local.tags
}

resource "azurerm_linux_web_app" "portal" {
  #checkov:skip=CKV_AZURE_13:Sign-in with Entra ID is done in the application (MSAL); App Service Authentication is not used.
  #checkov:skip=CKV_AZURE_17:Operators sign in with Entra ID; client certificates are not used.
  #checkov:skip=CKV_AZURE_88:Recordings live in Blob Storage, reached with the managed identity; the app mounts no file share.
  #checkov:skip=CKV_AZURE_222:The portal is reached over the internet by remote operators; access restrictions allow only the office VPN ranges.
  name                                           = "app-${local.name_prefix}"
  resource_group_name                            = azurerm_resource_group.main.name
  location                                       = azurerm_resource_group.main.location
  service_plan_id                                = azurerm_service_plan.main.id
  https_only                                     = true
  public_network_access_enabled                  = true
  virtual_network_subnet_id                      = azurerm_subnet.app.id
  ftp_publish_basic_authentication_enabled       = false
  webdeploy_publish_basic_authentication_enabled = false
  tags                                           = local.tags

  identity {
    type = "SystemAssigned"
  }

  site_config {
    always_on                         = true
    ftps_state                        = "Disabled"
    http2_enabled                     = true
    minimum_tls_version               = "1.2"
    health_check_path                 = "/healthz"
    health_check_eviction_time_in_min = 5
    vnet_route_all_enabled            = true
    ip_restriction_default_action     = "Deny"

    dynamic "ip_restriction" {
      for_each = var.operator_ip_ranges
      content {
        name       = "office-vpn-${ip_restriction.key}"
        ip_address = ip_restriction.value
        action     = "Allow"
        priority   = 100 + ip_restriction.key
      }
    }

    application_stack {
      python_version = "3.12"
    }

    # Recycle an instance that keeps answering with server errors.
    auto_heal_setting {
      action {
        action_type                    = "Recycle"
        minimum_process_execution_time = "00:05:00"
      }

      trigger {
        status_code {
          count             = 20
          interval          = "00:05:00"
          status_code_range = "500-599"
        }
      }
    }
  }

  logs {
    detailed_error_messages = true
    failed_request_tracing  = true

    http_logs {
      file_system {
        retention_in_days = 7
        retention_in_mb   = 35
      }
    }
  }

  app_settings = {
    RECORDINGS_ACCOUNT_URL = azurerm_storage_account.recordings.primary_blob_endpoint
    RECORDINGS_CONTAINER   = azurerm_storage_container.recordings.name
    KEY_VAULT_URI          = azurerm_key_vault.main.vault_uri
    LINK_TTL_MINUTES       = "15"
  }
}

resource "azurerm_monitor_diagnostic_setting" "portal" {
  name                       = "to-log-analytics"
  target_resource_id         = azurerm_linux_web_app.portal.id
  log_analytics_workspace_id = azurerm_log_analytics_workspace.main.id

  enabled_log {
    category = "AppServiceHTTPLogs"
  }

  enabled_log {
    category = "AppServiceAuditLogs"
  }

  enabled_metric {
    category = "AllMetrics"
  }
}
