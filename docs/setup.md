# One-time Azure DevOps setup

## Enable validation now

1. In Azure DevOps project `nipun-ai-labs`, connect the Azure Pipelines GitHub App to this repository only. Grant access to a Microsoft-hosted Ubuntu job. Confirm parallel job entitlement and cost.
2. Create pipeline `ci-validation` from GitHub using existing YAML `/pipelines/ci-validation.yml`. Leave variables, variable groups, secure files, environments and Azure connections empty. Keep fork secrets and elevated fork permissions disabled. Require maintainer review before running untrusted forks. Limit job token scope to the project and referenced repositories. Give the build service read access only.
3. Run main and open a docs-only PR. Verify both jobs use hosted agents, run both mock tests and finish without login or backend access. Require the resulting GitHub status check and independent review on main. Protect changes to YAML, scripts and Terraform. A deliberate formatting error should block merge. Revert it and verify green.

## Prepare privileged access

Use one Azure Resource Manager service connection named `sc-dev` for dev. Its name is defined once in [azure-cli.yml](../pipelines/templates/azure-cli.yml). If the endpoint already exists under another name, change that one value. The shared AzureCLI@2 task binds the endpoint directly through azureSubscription. No secrets or queue-time endpoint selection are needed.

1. In nipun-ai-labs open Project settings → Service connections → New service connection → Azure Resource Manager. Select workload identity federation. Use one single-tenant app registration and service principal. For manual setup, enter the tenant, subscription and client IDs and copy the generated issuer and subject exactly to the app's federated credential with audience `api://AzureADTokenExchange` for Azure public cloud. Verify and save.
2. Disable access for all pipelines. Under Pipeline permissions explicitly authorize the pipelines using terraform-bootstrap.yml, terraform-infra.yml, cluster-verify.yml and cluster-lifecycle.yml. Keep ci-validation and PR jobs disconnected. Add protected main branch control on the connection. Do not add an approval check to sc-dev or the dev environment.
3. All GitHub repositories in nipun-ai-labs can use the same protected platform deployment workflow. If repositories are in separate Azure DevOps projects in the same organization, an organization administrator can use the connection's Security → Project permissions to share it. Confirm the local endpoint name and restrict pipeline permissions in each project. Keep mutating jobs together in nipun-ai-labs so they share the exclusive lock on `dev`. See [Microsoft's service connection permissions guide](https://learn.microsoft.com/en-us/azure/devops/pipelines/policies/service-connection-permissions?view=azure-devops).
4. Treat every job using sc-dev as privileged. Azure grants are cumulative for the shared principal. Approval gates and folders cannot restrict its token to a particular operation or namespace. Protect edits to YAML, templates and scripts. Keep application-controlled code and untrusted artifacts out of credentialed jobs. Future application releases should request a protected platform workflow with fixed repository-to-namespace mappings, approved digests and namespace-scoped deployment authorization. Direct use of sc-dev by application code would break tenant isolation. Prove the separate Kubernetes authorization boundary in Milestone 3 before onboarding.

### Expected Azure IDs

Set `azure.subscription_id` and `azure.tenant_id` once in [dev variables](../terraform/environments/dev/variables.yml). Bootstrap, infrastructure, verification and lifecycle use these reviewed identifiers and reject a different Azure account. No Azure DevOps variables or Library group are needed for these IDs. Keep credentials, tokens and client secrets out of Git. Protect changes to this file through main branch review.

Have a subscription administrator register Microsoft.Storage, Microsoft.Network, Microsoft.Compute, Microsoft.ContainerService, Microsoft.ContainerRegistry and Microsoft.ManagedIdentity.

### Terraform owns both resource groups

Leave both groups absent for a fresh installation. Names and location come from [variables.yml](../terraform/environments/dev/variables.yml). Bootstrap creates `azurerm_resource_group.state` and protects it against destruction. Dev creates `module.platform.azurerm_resource_group.dev` in its own state. Infrastructure destroy preserves the backend unless you select Include backend. [Full sandbox teardown](provisioning.md#final-backend-decommission) requires deletion rights over both groups, plus blob access to all backend containers. Reserve both groups exclusively for their owning roots.

**First-run grants** differ from ongoing access. Before creation, give the shared federated identity subscription-level resource group read and write (`Microsoft.Resources/subscriptions/resourceGroups/read` and `Microsoft.Resources/subscriptions/resourceGroups/write`). Verify provider and name availability reads. Group creation permission alone cannot create resources inside the new group. See [Azure RBAC scope inheritance](https://learn.microsoft.com/en-us/azure/role-based-access-control/scope-overview).

For one-pass creation, use time-limited permissions inherited from the subscription for the specific resource operations below. Bootstrap needs storage account, blob service, container and management policy operations plus Entra blob data access. Infrastructure needs AKS, network, managed identity, registry and restricted role assignment operations. Keep dev state access scoped to the existing state container. Review the impact on other resources before assigning any inherited permissions. Avoid subscription-wide Owner or Contributor. If these temporary rights are inappropriate for a shared subscription, split creation at a reviewed group-only Terraform apply in a protected job, retain its state securely, assign the scoped grants, then resume from that state. The standard pipelines assume one-pass access.

After creation, replace temporary access with the following scoped grants. Restore the creation permissions for a rebuild after teardown.

Grant these permissions to the same sc-dev principal. Each row describes which operation needs the grant. Remove temporary grants promptly.

| Operation | Scope and access |
| --- | --- |
| Bootstrap | Contributor on the state group and Storage Blob Data Contributor for bootstrap and state access during initial creation or recovery. Remove broad backend rights after bootstrap and restore only for authorized maintenance. |
| Infrastructure | Subscription Reader for inventory, Contributor on the dev group, Storage Blob Data Contributor on the tfstate container. Limit Role Based Access Control Administrator delegation on the dev group to Network Contributor, Managed Identity Operator and AcrPull for service principals. Narrow to the two identity object IDs once known. |
| Acceptance | Cluster User on the dev AKS resource and Kubernetes read and probe rights described in [provisioning](provisioning.md). |
| Lifecycle | Dev group Contributor already permits AKS read, start and stop. Assign Storage Blob Data Contributor on the session container after removing broad bootstrap access. |

Container scope is the storage account ARM ID followed by `/blobServices/default/containers/tfstate`. Assign no Azure roles to CI. Restrict connection administration to platform owners. Configure [resource checks](https://learn.microsoft.com/en-us/azure/devops/pipelines/process/approvals?view=azure-devops) outside YAML. Require protected refs/heads/main on privileged connections and environments. Create one environment named `dev`. Under Approvals and checks add an exclusive lock with no approval step. Authorize the named deployment pipelines. Use this same environment across dev release stages with sequential lock behavior. Remove any existing human approval checks on shared dev resources that could block unattended runs. If production is introduced, configure its approvals separately on `prod`. See [provisioning](provisioning.md) for the manual privileged pipelines.

## Backend handoff and recovery

Azure Pipelines injects Terraform variables from the protected job. For authorized manual recovery only, copy each terraform.tfvars.example to terraform.tfvars beside it. Copy the IDs from dev variables and select a supported patch. Edit [dev variables](../terraform/environments/dev/variables.yml) for resource names, region, namespaces and backend settings. Verify global storage and registry name availability. Remove obsolete state_account and registry_name assignments from existing tfvars. Treat any backend location change as a state migration. Keep local tfvars and generated backend files outside Git. Supply ARM_CLIENT_ID, ARM_TENANT_ID, ARM_SUBSCRIPTION_ID, ARM_USE_OIDC=true and short-lived federation through the authorized task. For [Azure DevOps backend authentication](https://developer.hashicorp.com/terraform/language/backend/azurerm), supply ARM_OIDC_AZURE_SERVICE_CONNECTION_ID and expose the job token only to the protected task as SYSTEM_ACCESSTOKEN. Never put tokens in backend files or logs.

Bootstrap starts with local state on a secured runner. The first bootstrap apply creates the state group and storage from a saved plan, then migrates before the hosted runner is discarded. If interrupted after resource creation, recover by import on a secured runner. Terraform initializes its backend before reading locals. The following commands illustrate manual recovery. The helper uses Terraform's YAML decoder to render ignored backend files. Generate bootstrap configuration only after local creation and before migration, then regenerate before init on subsequent runs. Generate dev configuration before each dev init.

```powershell
# First migration from the repository root
./terraform/Write-BackendConfig.ps1 -Target bootstrap
terraform -chdir=terraform/bootstrap init -migrate-state -lockfile=readonly
terraform -chdir=terraform/bootstrap state list

# Separate dev job
./terraform/Write-BackendConfig.ps1 -Target dev
terraform -chdir=terraform/environments/dev init -backend-config=dev.tfbackend -lockfile=readonly
```

Confirm migration interactively on the secured runner or use -force-copy only after checking the destination is empty. Subsequent bootstrap jobs use ordinary init. Dev starts remotely at tfstate/platform/dev.tfstate. Never migrate bootstrap into that key. Stop on any unexpected empty state.

Native blob leases serialize Terraform writers. On lock failure identify the owning run and wait. Only after confirming no writer remains, use terraform force-unlock with the recorded lock ID in the affected root. For 403s check federation claims, container scope and RBAC propagation. Never enable storage keys as a workaround.

For recovery freeze jobs, preserve the current blob and version ID, undelete a deleted container within 30 days, then promote the selected previous blob version to current using Entra data access. Check lineage, serial and resource IDs in a secure session and review a refresh-only plan before resuming. If local bootstrap state is lost before migration, import existing resources into the bootstrap root. Never recreate storage blindly. Keep version backups restricted and review retention costs. Normal teardown targets dev only.


### Existing groups

Existing groups already tracked at the same Terraform addresses need no migration. A group that exists without matching state stops the pipeline. Inspect the subscription, region and full resource inventory. Recover missing state first. Only for approved adoption of an existing group, use Terraform import in a protected recovery session with the correct root and full ARM resource ID. Import any existing child resources as well. If bootstrap has no remote storage yet, keep its local state on that secured runner through storage creation and migration. Never delete an existing group to bypass the ownership check.

### Regional restrictions

The dev backend uses North Europe for the storage account. Its resource group and the AKS platform remain in West Europe. Confirm subscription eligibility for each service before provisioning.

For [Azure location eligibility errors](https://learn.microsoft.com/en-us/azure/azure-resource-manager/troubleshooting/error-region-access-policy), obtain access to the selected region or review another eligible region for the storage account. Before creating storage, change only `state.storage_region` in the dev YAML if approved. The top-level region controls the resource groups and workload platform. Do not change the region of an existing storage account without a migration plan.
