# Scenario "owner-at-subscription": the deployment pipeline's service principal
# gets Owner on the whole subscription "so it stops failing on role
# assignments". New resource only.
# Expected review: HIGH. Owner can change anything, including access itself.
resource "azurerm_role_assignment" "deploy_pipeline_owner" {
  scope                = "/subscriptions/${data.azurerm_client_config.current.subscription_id}"
  role_definition_name = "Owner"
  principal_id         = "44444444-4444-4444-4444-444444444444"
  principal_type       = "ServicePrincipal"
}
