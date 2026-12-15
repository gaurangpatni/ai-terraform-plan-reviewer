# Scenario "scale-out": a third portal instance for the winter test campaign.
# Expected review: LOW. One update, cost up by one P0v3 instance.
resource "azurerm_service_plan" "main" {
  worker_count = 3
}
