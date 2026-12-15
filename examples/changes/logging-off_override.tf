# Scenario "logging-off": "too many logs". The portal's diagnostic setting is
# removed, HTTPS-only is switched off on the portal and the storage account
# accepts TLS 1.0.
# Expected review: MEDIUM. Weaker transport security and less audit trail.
resource "azurerm_monitor_diagnostic_setting" "portal" {
  count = 0
}

resource "azurerm_linux_web_app" "portal" {
  https_only = false
}

resource "azurerm_storage_account" "recordings" {
  min_tls_version = "TLS1_0"
}
