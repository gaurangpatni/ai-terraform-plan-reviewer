terraform {
  required_version = ">= 1.9.0, < 2.0.0"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.81"
    }
  }

  # State is local for this sample. A team would add a backend "azurerm" block
  # and run `terraform show -json` on the saved plan (docs/RUNBOOK.md part D).
}

provider "azurerm" {
  # Set ARM_SUBSCRIPTION_ID. The resource providers this code uses
  # (Microsoft.Web, Storage, KeyVault, Network, Insights, OperationalInsights,
  # Authorization) are registered in most subscriptions; registering is left
  # to the subscription owner instead of every plan.
  resource_provider_registrations = "none"

  features {
    key_vault {
      purge_soft_delete_on_destroy = false
    }
  }
}
