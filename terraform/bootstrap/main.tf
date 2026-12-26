locals {
  env   = yamldecode(yamldecode(file("${path.module}/../../environments/dev/variables.yml")).variables.infrastructure)
  state = local.env.state
}

resource "azurerm_resource_group" "state" {
  name     = local.state.resource_group
  location = local.env.region
  lifecycle {
    prevent_destroy = true
  }
}

resource "azurerm_storage_account" "state" {
  name                            = local.state.account
  resource_group_name             = azurerm_resource_group.state.name
  location                        = local.env.region
  account_tier                    = "Standard"
  account_replication_type        = "LRS"
  account_kind                    = "StorageV2"
  shared_access_key_enabled       = false
  allow_nested_items_to_be_public = false
  default_to_oauth_authentication = true
  min_tls_version                 = "TLS1_2"
  blob_properties {
    versioning_enabled = true
    delete_retention_policy {
      days = 30
    }
    container_delete_retention_policy {
      days = 30
    }
  }
  lifecycle {
    prevent_destroy = true
  }
}

resource "azurerm_storage_container" "state" {
  name                  = local.state.container
  storage_account_id    = azurerm_storage_account.state.id
  container_access_type = "private"
  lifecycle {
    prevent_destroy = true
  }
}

resource "azurerm_storage_container" "bootstrap" {
  name                  = local.state.bootstrap_container
  storage_account_id    = azurerm_storage_account.state.id
  container_access_type = "private"
  lifecycle {
    prevent_destroy = true
  }
}

# Retain the cleanup policy for legacy plan blobs. Current runs keep no plans here.
resource "azurerm_storage_management_policy" "plans" {
  storage_account_id = azurerm_storage_account.state.id
  rule {
    name    = "expire-reviewed-plans"
    enabled = true
    filters {
      prefix_match = ["${azurerm_storage_container.state.name}/plans/"]
      blob_types   = ["blockBlob"]
    }
    actions {
      base_blob {
        delete_after_days_since_modification_greater_than = 1
      }
      version {
        delete_after_days_since_creation = 1
      }
    }
  }
  lifecycle {
    precondition {
      condition     = !startswith(local.state.key, "plans/")
      error_message = "The plans/ prefix is reserved for expiring binary plans."
    }
  }
}

resource "azurerm_storage_container" "sessions" {
  name                  = local.state.session_container
  storage_account_id    = azurerm_storage_account.state.id
  container_access_type = "private"

  lifecycle {
    prevent_destroy = true
    precondition {
      condition     = !contains([local.state.container, local.state.bootstrap_container], local.state.session_container)
      error_message = "Use a separate session container outside both Terraform state containers."
    }
  }
}
