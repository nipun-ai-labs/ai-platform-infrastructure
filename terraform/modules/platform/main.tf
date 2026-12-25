terraform {
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "= 4.64.0"
    }
  }
}

variable "tenant_id" {
  type = string
}
variable "registry_name" {
  type = string
}
variable "kubernetes_version" {
  type = string
}

resource "azurerm_resource_group" "dev" {
  name     = "rg-ai-labs-dev"
  location = "westeurope"
}

locals {
  group  = azurerm_resource_group.dev.name
  region = azurerm_resource_group.dev.location
}

resource "azurerm_virtual_network" "dev" {
  name                = "vnet-ai-labs-dev"
  resource_group_name = local.group
  location            = local.region
  address_space       = ["10.40.0.0/16"]
}

resource "azurerm_subnet" "nodes" {
  name                 = "snet-aks"
  resource_group_name  = local.group
  virtual_network_name = azurerm_virtual_network.dev.name
  address_prefixes     = ["10.40.0.0/24"]
}

resource "azurerm_user_assigned_identity" "control" {
  name                = "id-aks-ai-labs-dev"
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
  name                = var.registry_name
  resource_group_name = local.group
  location            = local.region
  sku                 = "Basic"
  admin_enabled       = false
  # AzureRM 4.64 uses registry RBAC by default. Verify before granting pulls.
}

resource "azurerm_kubernetes_cluster" "dev" {
  depends_on                        = [azurerm_role_assignment.network, azurerm_role_assignment.delegate]
  name                              = "aks-ai-labs-dev"
  dns_prefix                        = "aks-ai-labs-dev"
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
    name                         = "system"
    node_count                   = 2
    vm_size                      = "Standard_D4s_v5"
    os_sku                       = "Ubuntu"
    os_disk_type                 = "Managed"
    os_disk_size_gb              = 128
    only_critical_addons_enabled = false
    vnet_subnet_id               = azurerm_subnet.nodes.id
    upgrade_settings {
      max_surge                     = "1"
      drain_timeout_in_minutes      = 30
      node_soak_duration_in_minutes = 0
    }
  }
  network_profile {
    network_plugin      = "azure"
    network_plugin_mode = "overlay"
    network_policy      = "azure"
    service_cidr        = "10.41.0.0/16"
    dns_service_ip      = "10.41.0.10"
    pod_cidr            = "10.42.0.0/16"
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

output "contract" {
  value = {
    cluster_name          = azurerm_kubernetes_cluster.dev.name
    resource_group        = local.group
    registry_login_server = azurerm_container_registry.dev.login_server
    region                = local.region
  }
}



resource "azurerm_user_assigned_identity" "kubelet" {
  name                = "id-kubelet-ai-labs-dev"
  resource_group_name = local.group
  location            = local.region
}

resource "azurerm_role_assignment" "delegate" {
  scope                = azurerm_user_assigned_identity.kubelet.id
  principal_id         = azurerm_user_assigned_identity.control.principal_id
  role_definition_name = "Managed Identity Operator"
  principal_type       = "ServicePrincipal"
}
