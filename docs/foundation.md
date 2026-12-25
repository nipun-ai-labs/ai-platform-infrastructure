# Foundation design and evidence

The dev root owns one shared Free AKS cluster and one Basic ACR in westeurope. Two fixed Standard_D4ds_v4 Ubuntu nodes accept applications alongside system pods. A user-assigned control plane identity has Network Contributor on the node subnet and Managed Identity Operator on the dedicated kubelet identity. Only the latter receives AcrPull. AzureRM 4.64 does not expose the registry permission mode. Confirm classic registry RBAC before relying on AcrPull and block handoff if ABAC is enabled. Use a protected publisher enforcing repository ownership. Never give application pipelines shared push credentials.

Azure CNI Overlay uses 10.40.0.0/16 for the VNet, 10.40.0.0/24 for nodes, 10.41.0.0/16 for services and 10.42.0.0/16 for pods. Azure network policy is enabled. Tenant deny rules, quotas and admission controls arrive in Milestone 3. Keep the cluster empty until isolation is proven.

Hosted agents need outbound HTTPS to Azure DevOps, Entra, ARM, the public AKS API, ACR login and layer endpoints and storage blob endpoints. Public network reachability requires organizational approval. Entra and RBAC protect management and data access. Private containers disable anonymous access. No application ingress is defined. The Standard load balancer and one managed public address provide node egress. Account separately for load balancer rules and processed data, IPv4 hours and outbound transfer.

Before provisioning verify tenant and subscription, provider registration, regional SKU availability, eight free cores plus four surge cores in both regional and DDSv4 quotas, patch availability, subnet capacity and overlap with connected networks. Check name availability and registry mode. Price 20 hours, stopped and always-on in EUR including nodes, 128 GiB ephemeral OS disks included with compute, networking, registry, state versions and pipeline capacity. Require review above €30 or for any unknown price. Confirm live rates and actual billing before approval.

Publish only the consuming namespace's entry from deployment_contract as JSON through the protected infrastructure pipeline. The six entries describe intended namespaces. Move the list to the tenant catalog in Milestone 3. Applications never read Terraform state. Start manually, stop after use and verify Azure power state. Shutdown affects every tenant and retained resources can still incur charges. Scheduled stop, migration guards and approved teardown belong to later workflows.

## Local evidence

Base commit 03bc4987e62a5f5f61b41310d07fcd3e63a30100 plus the working tree, Windows amd64, PowerShell 7.6.11, Terraform 1.14.6 and AzureRM 4.64.0. Run the README command to reproduce. Record the merged commit and pipeline URL with hosted results.

- Recursive fmt, backend-disabled readonly init and validate passed in bootstrap, modules/platform and environments/dev.
- Two mocked plan tests passed for storage protection and platform configuration. Both pipeline YAML files parsed locally.
- Provider locks cover Windows and Linux amd64. Local validation used a filesystem mirror built from HashiCorp downloads checked against published SHA256 sums after registry connection resets. No independent signature verification was performed.
- Pending evidence includes hosted PR and main runs, federation, live preflight, cost review, state migration and recovery, actual image pulls, effective network isolation and a repeat no-change plan. No Azure resources were created.
