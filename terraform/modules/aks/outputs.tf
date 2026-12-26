output "contract" {
  value = {
    cluster_name          = azurerm_kubernetes_cluster.dev.name
    resource_group        = local.group
    registry_login_server = azurerm_container_registry.dev.login_server
    region                = local.region
  }
}
