output "deployment_contract" {
  value = { for namespace in local.env.namespaces :
    namespace => merge(module.platform.contract, { namespace = namespace })
  }
}
