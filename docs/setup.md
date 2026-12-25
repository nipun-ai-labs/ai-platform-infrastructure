# One-time Azure DevOps setup

## Enable validation now

1. In Azure DevOps project `nipun-ai-labs`, connect the Azure Pipelines GitHub App to this repository only. Grant access to a Microsoft-hosted Ubuntu job. Confirm parallel job entitlement and cost.
2. Create pipeline `ci-validation` from GitHub using existing YAML `/pipelines/ci-validation.yml`. Leave variables, variable groups, secure files, environments and Azure connections empty. Keep fork secrets and elevated fork permissions disabled. Require maintainer review before running untrusted forks. Limit job token scope to the project and referenced repositories. Give the build service read access only.
3. Run main and open a docs-only PR. Verify both jobs use hosted agents, run both mock tests and finish without login or backend access. Require the resulting GitHub status check and independent review on main. Protect changes to YAML, scripts and Terraform. A deliberate formatting error should block merge. Revert it and verify green.

## Prepare privileged access for later milestones

An Entra administrator creates a separate single-tenant app registration and service principal per row. In Project settings → Service connections create a manual Azure Resource Manager connection with workload identity federation. Enter tenant, subscription and application IDs. Copy the generated issuer and subject exactly into a federated credential on the app with audience `api://AzureADTokenExchange` for Azure public cloud. Verify and save. No client secrets. Disable open access and authorize only the indicated pipeline when it exists.

Have a subscription administrator pre-create the two named empty resource groups in westeurope and register Microsoft.Storage, Microsoft.Network, Microsoft.Compute, Microsoft.ContainerService, Microsoft.ContainerRegistry and Microsoft.ManagedIdentity. Import the groups into their respective roots before first plan using their full ARM IDs at `azurerm_resource_group.state` and `module.platform.azurerm_resource_group.dev`. This avoids subscription-wide Contributor. Reserve these groups for Terraform.

| Connection and sole pipeline | Grants to service principal object ID |
| --- | --- |
| sc-bootstrap / terraform-bootstrap | Contributor and Storage Blob Data Contributor at rg-ai-labs-tfstate for creation. Restrict ongoing access to authorized backend administrators. |
| sc-infra / terraform-infra | Contributor on rg-ai-labs-dev and Storage Blob Data Contributor on the tfstate container only. Grant Role Based Access Control Administrator at rg-ai-labs-dev with delegation conditions limiting writes and deletes to Network Contributor, Managed Identity Operator and AcrPull for service principals. Narrow to the two identity object IDs once known. |
| sc-config / cluster-configuration | Azure Kubernetes Service Cluster User Role and Azure Kubernetes Service RBAC Cluster Admin on aks-ai-labs-dev only. Protect as privileged. |
| sc-power / cluster-lifecycle | Custom role scoped to the AKS resource with only Microsoft.ContainerService/managedClusters/read, /start/action and /stop/action under the same prefix. |
| sc-app-<namespace> / corresponding release | Cluster User on AKS plus a reviewed namespace-only workload role at AKS-ID/namespaces/<namespace> after isolation tests. No state, policy, lifecycle or registry write grants. |

Container scope is the storage account ARM ID followed by `/blobServices/default/containers/tfstate`. Assign no Azure roles to CI. Restrict connection administration to platform owners. Configure [resource checks](https://learn.microsoft.com/en-us/azure/devops/pipelines/process/approvals?view=azure-devops) outside YAML. Require protected refs/heads/main on privileged connections and environments. Create separate bootstrap, dev-apply and dev-destroy environments with independent approvals and no self-approval. Give each app its own environment. Require every mutating stage across repositories to consume a common dev-lock environment with an exclusive lock and sequential behavior. Recheck power, plan age, commit, hash and state under lock. Require backup inventory and separate destruction approval. These pipelines are future work.

## Backend handoff and recovery

For later approved runs, copy each terraform.tfvars.example to terraform.tfvars beside it. Replace placeholder IDs, select a supported patch and verify both globally unique names. Copy dev.tfbackend.example to dev.tfbackend and match state_account. Keep actual inputs outside Git. Supply ARM_CLIENT_ID, ARM_TENANT_ID, ARM_SUBSCRIPTION_ID, ARM_USE_OIDC=true and short-lived federation through the authorized task. For [Azure DevOps backend authentication](https://developer.hashicorp.com/terraform/language/backend/azurerm), supply ARM_OIDC_AZURE_SERVICE_CONNECTION_ID and expose the job token only to the protected task as SYSTEM_ACCESSTOKEN. Never put tokens in backend files or logs.

Bootstrap starts with local state on a secured runner. During the first approved bootstrap job, import the group, review and create storage, then migrate **before the runner is discarded**. Retain an encrypted recovery copy until verified. Generate this file in terraform/bootstrap for migration and recreate it on every subsequent bootstrap job before init.

```powershell
# From repository root, replace the example account with the approved name
@'
terraform {
  backend "azurerm" {
    storage_account_name = "stnipunailabstfdev01"
    container_name       = "bootstrap"
    key                  = "bootstrap.tfstate"
    use_azuread_auth     = true
  }
}
'@ | Set-Content terraform/bootstrap/backend.generated.tf
terraform -chdir=terraform/bootstrap init -migrate-state -lockfile=readonly
terraform -chdir=terraform/bootstrap state list
terraform -chdir=terraform/environments/dev init -backend-config=dev.tfbackend -lockfile=readonly
```

Confirm migration interactively on the secured runner or use -force-copy only after checking the destination is empty and obtaining approval. Subsequent bootstrap jobs use ordinary init. Dev starts remotely at tfstate/platform/dev.tfstate. Never migrate bootstrap into that key. Stop on any unexpected empty state.

Native blob leases serialize Terraform writers. On lock failure identify the owning run and wait. Only after confirming no writer remains, use terraform force-unlock with the recorded lock ID in the affected root. For 403s check federation claims, container scope and RBAC propagation. Never enable storage keys as a workaround.

For recovery freeze jobs, preserve the current blob and version ID, undelete a deleted container within 30 days, then promote the selected previous blob version to current using Entra data access. Check lineage, serial and resource IDs in a secure session and review a refresh-only plan before resuming. If local bootstrap state is lost before migration, import existing resources into the bootstrap root. Never recreate storage blindly. Keep version backups restricted and review retention costs. Normal teardown targets dev only.
