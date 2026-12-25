terraform {
  backend "azurerm" {
    resource_group_name = "rg-ai-labs-tfstate"
    container_name      = "tfstate"
    key                 = "platform/dev.tfstate"
    use_azuread_auth    = true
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
  subscription_id                 = var.subscription_id
  tenant_id                       = var.tenant_id
  resource_provider_registrations = "none"
  storage_use_azuread             = true
}

variable "subscription_id" {
  type     = string
  nullable = false
}

variable "tenant_id" {
  type     = string
  nullable = false
}
