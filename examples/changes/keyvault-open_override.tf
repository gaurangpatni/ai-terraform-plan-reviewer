# Scenario "keyvault-open": "the CI runners cannot reach the vault", fixed by
# switching the Key Vault firewall default to Allow.
# Expected review: HIGH. The vault endpoint accepts traffic from any network.
resource "azurerm_key_vault" "main" {
  network_acls {
    default_action             = "Allow"
    bypass                     = "AzureServices"
    ip_rules                   = var.operator_ip_ranges
    virtual_network_subnet_ids = [azurerm_subnet.app.id]
  }
}
