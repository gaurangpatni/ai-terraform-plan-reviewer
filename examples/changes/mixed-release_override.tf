# Scenario "mixed-release": what looks like a routine release. Longer link
# lifetime in an app setting, the storage account renamed to the new naming
# convention, and the link-signing key rotated. Renaming a storage account
# forces a new account: the old one, with every recording in it, is deleted.
# Expected review: HIGH. The replacement is the line an approver must not miss.
resource "azurerm_storage_account" "recordings" {
  name = "strecordings${var.environment}${var.location_short}"
}

resource "azurerm_key_vault_secret" "signing_key" {
  value = "rotated-fixture-secret-7f3a9c"
}

resource "azurerm_linux_web_app" "portal" {
  app_settings = {
    RECORDINGS_ACCOUNT_URL = azurerm_storage_account.recordings.primary_blob_endpoint
    RECORDINGS_CONTAINER   = azurerm_storage_container.recordings.name
    KEY_VAULT_URI          = azurerm_key_vault.main.vault_uri
    LINK_TTL_MINUTES       = "60"
  }
}
