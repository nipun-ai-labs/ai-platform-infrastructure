# Milestone 2B provisioning

The [bootstrap pipeline](../pipelines/terraform-bootstrap.yml) and [infrastructure pipeline](../pipelines/terraform-infra.yml) run manually on protected main. Bootstrap and apply can create billable resources. The last 20-hour estimate was €34.52 before variable costs, above the €30 target. Use plan first to inspect costs before committing to deployment.

## Configure Azure DevOps once

1. Complete [federation and role setup](setup.md). Use the temporary first-run grants for Terraform to create both groups. Give sc-dev subscription Reader for inventory and quotas in addition to the documented scoped grants. Assign container access after bootstrap. Confirm name availability checks succeed. Do not grant subscription Contributor.
2. Create terraform-bootstrap and terraform-infra from their matching YAML files. Restrict the shared connection to the named platform pipelines. Protect connection and environment administration. Add branch control to **every** privileged connection and environment for protected refs/heads/main only. Reject unknown protection status. Disable queue-time variable overrides.
3. Use a single `dev` environment with an exclusive lock and sequential behavior. Configure the lock in Azure DevOps and authorize the named deployment pipelines. Leave manual approval checks off dev and sc-dev. Restrict permission to queue privileged runs because apply and destroy execute without a second prompt.
4. Confirm azure.tenant_id and azure.subscription_id in the dev YAML match sc-dev. Set aksVersion to an exact GA patch on terraform-infra. Review [dev configuration](../terraform/environments/dev/variables.yml), connected_ranges and the paid pipeline allocation. An empty list assumes no connected networks. Use zero only for confirmed free capacity.
5. Restrict run logs and artifacts to authorized operators. Set a short project retention period. Never share Terraform binaries or state with application pipelines. Deliver individual deployment-contracts JSON files through a separate approved handoff.

## Execution order

1. Queue terraform-bootstrap manually. The first run creates the protected state resource group and storage and migrates local state to the empty bootstrap key using Entra. A repeat run checks the remote inventory, allows creation of the isolated session container as the sole additive upgrade and requires a clean final plan. An existing account with missing state stops the run. Follow the [recovery procedure](setup.md) for interrupted creation.
2. Run terraform-infra with the default plan action after assigning sc-dev container access. Review the cost artifact, preflight and Terraform console diff. The first plan should show creation of the dev group. A plan-only run never authorizes execution.
3. Queue apply to create a fresh plan and automatically execute it after the dev lock and plan checks succeed. Drift, a changed context or a plan older than one hour requires a new run. Routine apply blocks deletes and replacements. Existing clusters must already be running.
4. After application, the job checks ARM inventory, node pool settings, registry mode and kubelet grant. It requires a no-change second plan before publishing the six contract files. Investigate any drift before another apply. Do not treat role assignment as proof of a working image pull.
5. For acceptance, use the verify action with the prerequisites below. Save the build URL, commit, version logs, cost report, diff and verification results. Configure [lifecycle automation](lifecycle.md) and assign a shutdown owner before provisioning.
6. To tear down dev, first check application owners, retention decisions, backups and restore evidence. Select destroy and supply an HTTPS inventoryReference linking that inventory. YAML checks the link format only. After automated checks the job deletes the dev group, registry and AKS without a manual approval. Bootstrap survives. Restore first-run permissions before rebuilding.

Saved plans use the private dev state container under plans/<run>/<job>.tfplan. The pipeline binds the SHA-256 digest to the operation, source, run, job, subscription, tenant, Kubernetes patch and timestamp. Under the dev lock it compares a fresh plan and applies only the original file with Terraform state locking. The job deletes the active plan after execution. A storage policy expires abandoned plan blobs and versions after one day, subject to Azure processing and soft-delete recovery windows. Restrict access throughout recovery. Never place state under plans/.

## Acceptance prerequisites

Use a protected platform configuration process to prepare the dedicated verification_namespace in variables.yml, enforce restricted Pod Security and deny network traffic. Do not grant namespace creation to sc-dev. On the cluster grant that identity Cluster User plus a custom Azure Kubernetes RBAC role with read data actions for nodes, services and networking.k8s.io ingresses. At the verification namespace only, grant pod read, write and delete. Use a protected publisher to seed a trusted Linux image containing /bin/sh. Set approvedSmokeImage to the approved immutable value in the form `<registry>.azurecr.io/platform/pull-check@sha256:<64 lowercase hex characters>`. Restrict edits to platform reviewers.

The hosted agent must have kubectl, kubelogin, jq and Azure CLI available. Verify uses a temporary Entra kubeconfig, checks both nodes Ready, excludes public Service types and Ingress objects, and requires a short-lived non-root pod to pull the exact image with Always and exit successfully without image pull secrets. It removes the pod and kubeconfig. If interrupted, inspect the named pull-check pod in the dedicated namespace. The active deadline bounds execution. No application deployments are performed.

## Node storage and restart checks

Each [Standard_D4ds_v4](https://learn.microsoft.com/en-us/azure/virtual-machines/sizes/general-purpose/ddsv4-series) has 150 GiB of temporary storage. Preflight requires advertised ephemeral OS support and space for the configured 128 GiB disk. Never use node-local files for durable data. Rehydrate models and caches from an approved source and verify integrity and readiness after restart. Before rollout, verify AKS accepts the SKU and disk combination in West Europe, then test stop/start and a cold image pull. Review any existing pool change for replacement before applying.

## Interpretation

Capacity checks require 12 free regional and DDSv4 cores for a fresh deployment including surge. For a matching running pool, the check credits existing nodes and still reserves headroom for surge. Quota checks cannot guarantee hardware availability. Name availability does not prove Terraform ownership. Confirm existing resource IDs against state before importing. Backend access is checked during initialization.

The [Azure Retail Prices API](https://learn.microsoft.com/en-us/rest/api/cost-management/retail-prices/azure-retail-prices) supplies public EUR consumption rates. The model uses a 730-hour month and prices two Linux workers for 0, 20 or 730 hours. Ephemeral OS storage is included in compute. It assumes an outbound load balancer, one IPv4 address, Basic ACR and configured blob storage usage all month. Verify disk placement and actual billable network rules after provisioning. Unknown or ambiguous rates stay unpriced. Usage charges for transfer, processed data, transactions and old versions require manual review.

The cost estimate is advisory. Unpriced items and a 20-hour estimate above €30 generate warnings. Neither warning pauses dev execution.

## Local checks

With Python 3.11+, PowerShell 7.3+ and Terraform 1.14.6 on PATH, run the README validation command. Tests use synthetic inputs and the actual environment YAML. To query only public rates from PowerShell, run the following from the repository root.

```powershell
$env:AGENT_TEMPDIRECTORY = [System.IO.Path]::GetTempPath()
python -B pipelines/scripts/cost.py
Get-Content (Join-Path $env:AGENT_TEMPDIRECTORY cost.md)
```
