variable "tenant_id" {
  type = string
}

variable "kubernetes_version" {
  type = string
}

variable "region" {
  type = string
}

variable "names" {
  type = object({
    resource_group   = string
    cluster          = string
    registry         = string
    network          = string
    subnet           = string
    control_identity = string
    kubelet_identity = string
    node_pool        = string
  })
  validation {
    condition     = can(regex("^[a-z0-9]{5,50}$", var.names.registry))
    error_message = "Use 5 to 50 lowercase letters or digits for the registry."
  }
}
variable "capacity" {
  type = object({
    vm_size   = string
    nodes     = number
    surge     = number
    disk_type = string
    disk_gb   = number
  })
}

variable "network" {
  type = object({
    vnet     = string
    subnet   = string
    services = string
    dns      = string
    pods     = string
  })
}
