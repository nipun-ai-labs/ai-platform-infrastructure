variable "kubernetes_version" {
  type = string
  validation {
    condition     = can(regex("^1[.][0-9]+[.][0-9]+$", var.kubernetes_version))
    error_message = "Supply a regionally supported AKS patch version."
  }
}

variable "registry_name" {
  type    = string
  default = "acrnipunailabsdev"
  validation {
    condition     = can(regex("^[a-z0-9]{5,50}$", var.registry_name))
    error_message = "Use 5 to 50 lowercase letters or digits."
  }
}

module "platform" {
  tenant_id          = var.tenant_id
  source             = "../../modules/platform"
  kubernetes_version = var.kubernetes_version
  registry_name      = var.registry_name
}

output "deployment_contract" {
  value = { for namespace in ["inference", "gateway", "agents", "evaluation", "meal-api", "meal-web"] :
    namespace => merge(module.platform.contract, { namespace = namespace })
  }
}
