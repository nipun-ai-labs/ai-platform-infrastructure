locals {
  env = yamldecode(file("${path.module}/variables.yml"))
}

module "platform" {
  source             = "../../modules/platform"
  tenant_id          = local.env.azure.tenant_id
  kubernetes_version = var.kubernetes_version
  capacity           = local.env.capacity
  network            = local.env.network
  region             = local.env.region
  names              = local.env.platform
}
