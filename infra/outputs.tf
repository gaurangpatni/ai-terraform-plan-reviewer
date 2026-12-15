output "portal_hostname" {
  description = "Default host name of the fleet operations portal."
  value       = azurerm_linux_web_app.portal.default_hostname
}

output "recordings_account_name" {
  description = "Name of the drive-recording storage account."
  value       = azurerm_storage_account.recordings.name
}

output "key_vault_uri" {
  description = "URI of the Key Vault that holds the link-signing key."
  value       = azurerm_key_vault.main.vault_uri
}
