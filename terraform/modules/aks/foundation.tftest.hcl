mock_provider "azurerm" {}

run "shared_cpu_platform" {
  command = plan
  variables {
    tenant_id          = "00000000-0000-0000-0000-000000000000"
    names              = yamldecode(yamldecode(file("../../../environments/dev/variables.yml")).variables.infrastructure).platform
    capacity           = yamldecode(yamldecode(file("../../../environments/dev/variables.yml")).variables.infrastructure).capacity
    network            = yamldecode(yamldecode(file("../../../environments/dev/variables.yml")).variables.infrastructure).network
    region             = yamldecode(yamldecode(file("../../../environments/dev/variables.yml")).variables.infrastructure).region
    kubernetes_version = "1.34.0"
  }

  assert {
    condition = (
      azurerm_resource_group.dev.name == var.names.resource_group &&
      azurerm_resource_group.dev.location == var.region &&
      azurerm_user_assigned_identity.kubelet.location == var.region &&
      azurerm_user_assigned_identity.control.location == var.region &&
      azurerm_kubernetes_cluster.dev.location == var.region &&
      azurerm_kubernetes_cluster.dev.resource_group_name == azurerm_resource_group.dev.name &&
      azurerm_container_registry.dev.resource_group_name == azurerm_resource_group.dev.name
    )
    error_message = "AKS and ACR must use the Terraform-managed dev group."
  }
  assert {
    condition = (
      azurerm_kubernetes_cluster.dev.sku_tier == "Free" &&
      azurerm_kubernetes_cluster.dev.default_node_pool[0].node_count == 1 &&
      azurerm_kubernetes_cluster.dev.default_node_pool[0].vm_size == "Standard_D4ds_v4" &&
      azurerm_kubernetes_cluster.dev.default_node_pool[0].os_disk_type == "Ephemeral" &&
      azurerm_kubernetes_cluster.dev.default_node_pool[0].os_disk_size_gb == 128 &&
      azurerm_kubernetes_cluster.dev.default_node_pool[0].upgrade_settings[0].max_surge == "1" &&
      !azurerm_kubernetes_cluster.dev.default_node_pool[0].only_critical_addons_enabled
    )
    error_message = "Keep the fixed shared CPU pool and one surge node."
  }
  assert {
    condition = (
      azurerm_kubernetes_cluster.dev.local_account_disabled &&
      azurerm_kubernetes_cluster.dev.azure_active_directory_role_based_access_control[0].azure_rbac_enabled &&
      azurerm_kubernetes_cluster.dev.oidc_issuer_enabled &&
      azurerm_kubernetes_cluster.dev.workload_identity_enabled &&
      azurerm_kubernetes_cluster.dev.network_profile[0].network_plugin_mode == "overlay" &&
      azurerm_kubernetes_cluster.dev.network_profile[0].network_policy == "azure"
    )
    error_message = "Enforce Entra, workload identity and network policy."
  }
  assert {
    condition = (
      !azurerm_container_registry.dev.admin_enabled &&
      azurerm_container_registry.dev.sku == "Basic" &&
      azurerm_role_assignment.pull.role_definition_name == "AcrPull"
    )
    error_message = "Keep Basic ACR with registry RBAC and admin disabled."
  }
}
