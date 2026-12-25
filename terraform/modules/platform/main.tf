resource "azurerm_resource_group" "dev" {
  name     = var.names.resource_group
  location = var.region
}

locals {
  group  = azurerm_resource_group.dev.name
  region = azurerm_resource_group.dev.location
}

resource "azurerm_virtual_network" "dev" {
  name                = var.names.network
  resource_group_name = local.group
  location            = local.region
  address_space       = [var.network.vnet]
}

resource "azurerm_subnet" "nodes" {
  name                 = var.names.subnet
  resource_group_name  = local.group
  virtual_network_name = azurerm_virtual_network.dev.name
  address_prefixes     = [var.network.subnet]
}

resource "azurerm_user_assigned_identity" "control" {
  name                = var.names.control_identity
  resource_group_name = local.group
  location            = local.region
}

resource "azurerm_role_assignment" "network" {
  scope                = azurerm_subnet.nodes.id
  principal_id         = azurerm_user_assigned_identity.control.principal_id
  role_definition_name = "Network Contributor"
  principal_type       = "ServicePrincipal"
}

resource "azurerm_container_registry" "dev" {
  name                = var.names.registry
  resource_group_name = local.group
  location            = local.region
  sku                 = "Basic"
  admin_enabled       = false
  # AzureRM 4.64 uses registry RBAC by default. Verify before granting pulls.
}

resource "azurerm_kubernetes_cluster" "dev" {
  depends_on                        = [azurerm_role_assignment.network, azurerm_role_assignment.delegate]
  name                              = var.names.cluster
  dns_prefix                        = var.names.cluster
  resource_group_name               = local.group
  location                          = local.region
  sku_tier                          = "Free"
  kubernetes_version                = var.kubernetes_version
  role_based_access_control_enabled = true
  local_account_disabled            = true
  oidc_issuer_enabled               = true
  workload_identity_enabled         = true

  kubelet_identity {
    client_id                 = azurerm_user_assigned_identity.kubelet.client_id
    object_id                 = azurerm_user_assigned_identity.kubelet.principal_id
    user_assigned_identity_id = azurerm_user_assigned_identity.kubelet.id
  }
  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.control.id]
  }
  azure_active_directory_role_based_access_control {
    tenant_id          = var.tenant_id
    azure_rbac_enabled = true
  }
  default_node_pool {
    name                         = var.names.node_pool
    node_count                   = var.capacity.nodes
    vm_size                      = var.capacity.vm_size
    os_sku                       = "Ubuntu"
    os_disk_type                 = var.capacity.disk_type
    os_disk_size_gb              = var.capacity.disk_gb
    only_critical_addons_enabled = false
    vnet_subnet_id               = azurerm_subnet.nodes.id
    upgrade_settings {
      max_surge                     = tostring(var.capacity.surge)
      drain_timeout_in_minutes      = 30
      node_soak_duration_in_minutes = 0
    }
  }
  network_profile {
    network_plugin      = "azure"
    network_plugin_mode = "overlay"
    network_policy      = "azure"
    service_cidr        = var.network.services
    dns_service_ip      = var.network.dns
    pod_cidr            = var.network.pods
    outbound_type       = "loadBalancer"
    load_balancer_sku   = "standard"
    load_balancer_profile {
      managed_outbound_ip_count = 1
    }
  }
}

resource "azurerm_role_assignment" "pull" {
  scope                = azurerm_container_registry.dev.id
  principal_id         = azurerm_user_assigned_identity.kubelet.principal_id
  principal_type       = "ServicePrincipal"
  role_definition_name = "AcrPull"
}

resource "azurerm_user_assigned_identity" "kubelet" {
  name                = var.names.kubelet_identity
  resource_group_name = local.group
  location            = local.region
}

resource "azurerm_role_assignment" "delegate" {
  scope                = azurerm_user_assigned_identity.kubelet.id
  principal_id         = azurerm_user_assigned_identity.control.principal_id
  role_definition_name = "Managed Identity Operator"
  principal_type       = "ServicePrincipal"
}
