# One-time Azure DevOps setup

## Enable validation now

1. In Azure DevOps project `nipun-ai-labs`, connect the Azure Pipelines GitHub App to this repository only. Grant access to a Microsoft-hosted Ubuntu job. Confirm parallel job entitlement and cost.
2. Create pipeline `ci-validation` from GitHub using existing YAML `/pipelines/ci-validation.yml`. Leave variables, variable groups, secure files, environments and Azure connections empty. Keep fork secrets and elevated fork permissions disabled. Require maintainer review before running untrusted forks. Limit job token scope to the project and referenced repositories. Give the build service read access only.
3. Run main and open a docs-only PR. Verify both jobs use hosted agents, run both mock tests and finish without login or backend access. Require the resulting GitHub status check and independent review on main. Protect changes to YAML, scripts and Terraform. A deliberate formatting error should block merge. Revert it and verify green.

## Prepare privileged access

An Entra administrator creates a separate single-tenant app registration and service principal per row. In Project settings → Service connections create a manual Azure Resource Manager connection with workload identity federation. Enter tenant, subscription and application IDs. Copy the generated issuer and subject exactly into a federated credential on the app with audience `api://AzureADTokenExchange` for Azure public cloud. Verify and save. No client secrets. Disable open access and authorize only the indicated pipeline when it exists.

Have a subscription administrator register Microsoft.Storage, Microsoft.Network, Microsoft.Compute, Microsoft.ContainerService, Microsoft.ContainerRegistry and Microsoft.ManagedIdentity.

### Terraform owns both resource groups

Leave both groups absent for a fresh installation. Names and location come from [variables.yml](../terraform/environments/dev/variables.yml). Bootstrap creates `azurerm_resource_group.state` and protects it against destruction. Dev creates `module.platform.azurerm_resource_group.dev` in its own state. The approved dev destroy includes only the dev group and its resources. Reserve both groups exclusively for their owning roots.

**First-run grants** differ from ongoing access. Before creation, give the corresponding federated identity subscription-level resource group read and write (`Microsoft.Resources/subscriptions/resourceGroups/read` and `Microsoft.Resources/subscriptions/resourceGroups/write`). Verify provider and name availability reads. Group creation permission alone cannot create resources inside the new group. See [Azure RBAC scope inheritance](https://learn.microsoft.com/en-us/azure/role-based-access-control/scope-overview).

For one-pass creation, use time-limited permissions inherited from the subscription for the specific resource operations below. Bootstrap needs storage account, blob service, container and management policy operations plus Entra blob data access. Infrastructure needs AKS, network, managed identity, registry and restricted role assignment operations. Keep dev state access scoped to the existing state container. Review the impact on other resources before assigning any inherited permissions. Avoid subscription-wide Owner or Contributor. If these temporary rights are inappropriate for a shared subscription, split creation at a reviewed group-only Terraform apply in a protected job, retain its state securely, assign the scoped grants, then resume from that state. The standard pipelines assume one-pass access.

After creation, replace temporary access with the following scoped grants. Restore the creation permissions for a rebuild after teardown.

| Connection and sole pipeline | Grants to service principal object ID |
| --- | --- |
| sc-bootstrap / terraform-bootstrap | Contributor and Storage Blob Data Contributor at rg-ai-labs-tfstate. Restrict ongoing access to authorized backend administrators. |
| sc-infra / terraform-infra | Contributor on rg-ai-labs-dev and Storage Blob Data Contributor on the tfstate container only. Grant Role Based Access Control Administrator at rg-ai-labs-dev with delegation conditions limiting writes and deletes to Network Contributor, Managed Identity Operator and AcrPull for service principals. Narrow to the two identity object IDs once known. |
| sc-config / cluster-configuration | Azure Kubernetes Service Cluster User Role and Azure Kubernetes Service RBAC Cluster Admin on aks-ai-labs-dev only. Protect as privileged. |
| sc-verify / terraform-infra verify | Cluster User on the dev AKS resource. Grant read-only checks and probe access as described in provisioning. No state or registry write access. |
| sc-power / cluster-lifecycle | Custom role scoped to the AKS resource with only Microsoft.ContainerService/managedClusters/read, /start/action and /stop/action under the same prefix. |
| sc-app-<namespace> / corresponding release | Cluster User on AKS plus a reviewed namespace-only workload role at AKS-ID/namespaces/<namespace> after isolation tests. No state, policy, lifecycle or registry write grants. |

Container scope is the storage account ARM ID followed by `/blobServices/default/containers/tfstate`. Assign no Azure roles to CI. Restrict connection administration to platform owners. Configure [resource checks](https://learn.microsoft.com/en-us/azure/devops/pipelines/process/approvals?view=azure-devops) outside YAML. Require protected refs/heads/main on privileged connections and environments. Create separate dev-bootstrap, dev-apply and dev-destroy environments with independent approvals and no self-approval. Give each app its own environment. Require every mutating stage across repositories to consume a common dev-lock environment with an exclusive lock and sequential behavior. Recheck power, plan age, commit, hash and state under lock. Require backup inventory and separate destruction approval. See [provisioning](provisioning.md) for the manual privileged pipelines.

## Backend handoff and recovery

Azure Pipelines injects Terraform variables from the protected job. For authorized manual recovery only, copy each terraform.tfvars.example to terraform.tfvars beside it. Replace placeholder IDs and select a supported patch. Edit [dev variables](../terraform/environments/dev/variables.yml) for resource names, region, namespaces and backend settings. Verify global storage and registry name availability. Remove obsolete state_account and registry_name assignments from existing tfvars. Treat any backend location change as a state migration. Keep actual inputs outside Git. Supply ARM_CLIENT_ID, ARM_TENANT_ID, ARM_SUBSCRIPTION_ID, ARM_USE_OIDC=true and short-lived federation through the authorized task. For [Azure DevOps backend authentication](https://developer.hashicorp.com/terraform/language/backend/azurerm), supply ARM_OIDC_AZURE_SERVICE_CONNECTION_ID and expose the job token only to the protected task as SYSTEM_ACCESSTOKEN. Never put tokens in backend files or logs.

Bootstrap starts with local state on a secured runner. The first approved bootstrap job creates the state group and storage from a saved plan, then migrates before the hosted runner is discarded. If interrupted after resource creation, recover by import on a secured runner. Terraform initializes its backend before reading locals. The following commands illustrate manual recovery. The helper uses Terraform's YAML decoder to render ignored backend files. Generate bootstrap configuration only after local creation and before migration, then regenerate before init on subsequent runs. Generate dev configuration before each dev init.

```powershell
# First approved migration from the repository root
./terraform/Write-BackendConfig.ps1 -Target bootstrap
terraform -chdir=terraform/bootstrap init -migrate-state -lockfile=readonly
terraform -chdir=terraform/bootstrap state list

# Separate dev job
./terraform/Write-BackendConfig.ps1 -Target dev
terraform -chdir=terraform/environments/dev init -backend-config=dev.tfbackend -lockfile=readonly
```

Confirm migration interactively on the secured runner or use -force-copy only after checking the destination is empty and obtaining approval. Subsequent bootstrap jobs use ordinary init. Dev starts remotely at tfstate/platform/dev.tfstate. Never migrate bootstrap into that key. Stop on any unexpected empty state.

Native blob leases serialize Terraform writers. On lock failure identify the owning run and wait. Only after confirming no writer remains, use terraform force-unlock with the recorded lock ID in the affected root. For 403s check federation claims, container scope and RBAC propagation. Never enable storage keys as a workaround.

For recovery freeze jobs, preserve the current blob and version ID, undelete a deleted container within 30 days, then promote the selected previous blob version to current using Entra data access. Check lineage, serial and resource IDs in a secure session and review a refresh-only plan before resuming. If local bootstrap state is lost before migration, import existing resources into the bootstrap root. Never recreate storage blindly. Keep version backups restricted and review retention costs. Normal teardown targets dev only.


### Existing groups

Existing groups already tracked at the same Terraform addresses need no migration. A group that exists without matching state stops the pipeline. Inspect the subscription, region and full resource inventory. Recover missing state first. Only for approved adoption of an existing group, use Terraform import in a protected recovery session with the correct root and full ARM resource ID. Import any existing child resources as well. If bootstrap has no remote storage yet, keep its local state on that secured runner through storage creation and migration. Never delete an existing group to bypass the ownership check.
