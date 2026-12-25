variable "subscription_id" {
  type     = string
  nullable = false
}

variable "tenant_id" {
  type     = string
  nullable = false
}

variable "kubernetes_version" {
  type = string
  validation {
    condition     = can(regex("^1[.][0-9]+[.][0-9]+$", var.kubernetes_version))
    error_message = "Supply a regionally supported AKS patch version."
  }
}
