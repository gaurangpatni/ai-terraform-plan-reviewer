# Scenario "public-storage": "make the recordings reachable for the external
# labelling vendor". The firewall default becomes Allow, anonymous blob access
# is allowed on the account and the container is set to public blob access.
# Expected review: HIGH. Personal data becomes reachable from the internet.
resource "azurerm_storage_account" "recordings" {
  allow_nested_items_to_be_public = true

  network_rules {
    default_action             = "Allow"
    bypass                     = ["AzureServices"]
    ip_rules                   = [for r in var.operator_ip_ranges : replace(r, "/32", "")]
    virtual_network_subnet_ids = [azurerm_subnet.app.id]
  }
}

resource "azurerm_storage_container" "recordings" {
  container_access_type = "blob"
}
