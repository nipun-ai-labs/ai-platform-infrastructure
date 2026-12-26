locals {
  env = yamldecode(yamldecode(file("${path.module}/../../environments/dev/variables.yml")).variables.infrastructure)
}

module "platform" {
  source             = "../modules/aks"
  tenant_id          = local.env.azure.tenant_id
  kubernetes_version = var.kubernetes_version
  capacity           = local.env.capacity
  network            = local.env.network
  region             = local.env.region
  names              = local.env.platform
}
