terraform {
  backend "azurerm" {
    use_azuread_auth = true
  }
  required_version = "= 1.14.6"
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "= 4.64.0"
    }
  }
}

provider "azurerm" {
  features {}
  subscription_id                 = local.env.azure.subscription_id
  tenant_id                       = local.env.azure.tenant_id
  resource_provider_registrations = "none"
  storage_use_azuread             = true
}
