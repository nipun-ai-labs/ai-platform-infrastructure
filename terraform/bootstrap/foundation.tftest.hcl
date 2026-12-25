mock_provider "azurerm" {}

run "protected_backend" {
  command = plan
  variables {
    subscription_id = "00000000-0000-0000-0000-000000000000"
    tenant_id       = "00000000-0000-0000-0000-000000000000"
    state_account   = "stnipunailabstfdev01"
  }
  assert {
    condition = (
      !azurerm_storage_account.state.shared_access_key_enabled &&
      !azurerm_storage_account.state.allow_nested_items_to_be_public &&
      azurerm_storage_account.state.blob_properties[0].versioning_enabled &&
      azurerm_storage_account.state.blob_properties[0].delete_retention_policy[0].days >= 30 &&
      azurerm_storage_account.state.blob_properties[0].container_delete_retention_policy[0].days >= 30 &&
      azurerm_storage_container.state.container_access_type == "private"
    )
    error_message = "Require private, recoverable Entra-only storage."
  }
}
