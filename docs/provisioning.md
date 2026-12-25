# Milestone 2B provisioning

The [bootstrap pipeline](../pipelines/terraform-bootstrap.yml) and [infrastructure pipeline](../pipelines/terraform-infra.yml) run manually on protected main. Bootstrap and apply can create billable resources. The last 20-hour estimate was €34.52 before variable costs, above the €30 target. Review the current run's cost report before any deployment.

## Configure Azure DevOps once

1. Complete [federation and role setup](setup.md). Use the temporary first-run grants for Terraform to create both groups. Give sc-dev subscription Reader for inventory and quotas in addition to the documented scoped grants. Assign container access after bootstrap. Confirm name availability checks succeed. Do not grant subscription Contributor.
2. Create terraform-bootstrap and terraform-infra from their matching YAML files. Restrict the shared connection to the named platform pipelines. Protect connection and environment administration. Add branch control to **every** privileged connection and environment for protected refs/heads/main only. Reject unknown protection status. Disable queue-time variable overrides.
3. Create dev-bootstrap, dev-apply and dev-destroy environments with independent approvals, no self-approval and separate destruction reviewers. Require explicit budget exception approval for incomplete or above-limit estimates on dev-apply. Require a second reviewer for migration or backup concerns. Add an exclusive lock to dev-lock and require it in all mutating pipelines across repositories. YAML references these resources but cannot install their external checks. Verify checks before granting access.
4. Set expectedTenantId and expectedSubscriptionId on both pipelines. Set aksVersion to an exact GA patch on terraform-infra. Keep these values outside Git. Review [dev configuration](../terraform/environments/dev/variables.yml), connected_ranges and the paid pipeline allocation. An empty list assumes no connected networks. Use zero only for confirmed free capacity.
5. Restrict run logs and artifacts to authorized operators. Set a short project retention period. Never share Terraform binaries or state with application pipelines. Deliver individual deployment-contracts JSON files through a separate approved handoff.

## Execution order

1. Approve bootstrap only for the reviewed environment YAML, backend changes and expected storage cost. The first run creates the protected state resource group and storage and migrates local state to the empty bootstrap key using Entra. A repeat run checks the remote inventory, allows creation of the isolated session container as the sole additive upgrade and requires a clean final plan. An existing account with missing state stops the run. Follow the [recovery procedure](setup.md) for interrupted creation. The bootstrap approval covers first creation before its local plan is generated.
2. Run terraform-infra with the default plan action after assigning sc-dev container access. Review the cost artifact, preflight and Terraform console diff. The first plan should show creation of the dev group. A plan-only run never authorizes execution.
3. Queue apply for a fresh plan in the same run as its approval. Review that run's commit, tenant, subscription, cost report, resource diff and digest. Approve the exact change in dev-apply within one hour. Rejection, drift, elapsed time or a changed context requires a new run. All deletes and replacements are blocked on routine apply. Existing clusters must already be running.
4. After application, the job checks ARM inventory, node pool settings, registry mode and kubelet grant. It requires a no-change second plan before publishing the six contract files. Investigate any drift before another apply. Do not treat role assignment as proof of a working image pull.
5. For acceptance, use the verify action with the prerequisites below. Save the build URL, commit, version logs, cost report, diff and verification results. Configure [lifecycle automation](lifecycle.md) and assign a shutdown owner before provisioning.
6. Only for approved teardown, supply an HTTPS inventoryReference linking reviewed application owners, data retention decisions, backups, restore evidence and sign-off. Use destroy and review the Azure inventory plus delete-only plan in dev-destroy. The link format is checked in YAML. Reviewers must verify its contents. Destruction includes the dev group, registry and AKS. Bootstrap survives. Restore first-run permissions before rebuilding. Terraform recreates the dev group on the next approved apply.

Saved plans use the private dev state container under plans/<run>/<job>.tfplan. The pipeline binds the SHA-256 digest to the operation, source, run, job, subscription, tenant, Kubernetes patch and timestamp. Under dev-lock it compares a fresh plan and applies only the original file with Terraform state locking. The job deletes the active plan after execution. A storage policy expires abandoned plan blobs and versions after one day, subject to Azure processing and soft-delete recovery windows. Restrict access throughout recovery. Never place state under plans/.

## Acceptance prerequisites

Use a protected platform configuration process to prepare the dedicated verification_namespace in variables.yml, enforce restricted Pod Security and deny network traffic. Do not grant namespace creation to sc-dev. On the cluster grant that identity Cluster User plus a custom Azure Kubernetes RBAC role with read data actions for nodes, services and networking.k8s.io ingresses. At the verification namespace only, grant pod read, write and delete. Use a protected publisher to seed a trusted Linux image containing /bin/sh. Set approvedSmokeImage to the approved immutable value in the form `<registry>.azurecr.io/platform/pull-check@sha256:<64 lowercase hex characters>`. Restrict edits to platform reviewers.

The hosted agent must have kubectl, kubelogin, jq and Azure CLI available. Verify uses a temporary Entra kubeconfig, checks both nodes Ready, excludes public Service types and Ingress objects, and requires a short-lived non-root pod to pull the exact image with Always and exit successfully without image pull secrets. It removes the pod and kubeconfig. If interrupted, inspect the named pull-check pod in the dedicated namespace. The active deadline bounds execution. No application deployments are performed.

## Node storage and restart checks

Each [Standard_D4ds_v4](https://learn.microsoft.com/en-us/azure/virtual-machines/sizes/general-purpose/ddsv4-series) has 150 GiB of temporary storage. Preflight requires advertised ephemeral OS support and space for the configured 128 GiB disk. Never use node-local files for durable data. Rehydrate models and caches from an approved source and verify integrity and readiness after restart. Before rollout, verify AKS accepts the SKU and disk combination in West Europe, then test stop/start and a cold image pull. Review any existing pool change for replacement before applying.

## Interpretation

Capacity checks require 12 free regional and DDSv4 cores for a fresh deployment including surge. For a matching running pool, the check credits existing nodes and still reserves headroom for surge. Quota checks cannot guarantee hardware availability. Name availability does not prove Terraform ownership. Confirm existing resource IDs against state before importing. Backend access is checked during initialization.

The [Azure Retail Prices API](https://learn.microsoft.com/en-us/rest/api/cost-management/retail-prices/azure-retail-prices) supplies public EUR consumption rates. The model uses a 730-hour month and prices two Linux workers for 0, 20 or 730 hours. Ephemeral OS storage is included in compute. It assumes an outbound load balancer, one IPv4 address, Basic ACR and configured blob storage usage all month. Verify disk placement and actual billable network rules after provisioning. Unknown or ambiguous rates stay unpriced. Usage charges for transfer, processed data, transactions and old versions require manual review.

A subtotal is never a spending cap. Explicit review is required for incomplete estimates or a 20-hour estimate above €30. The current report always requires review because variable usage remains unpriced. The warning has no authority to deploy. Configure all external checks before enabling execution.

## Local checks

With Python 3.11+, PowerShell 7.3+ and Terraform 1.14.6 on PATH, run the README validation command. Tests use synthetic inputs and the actual environment YAML. To query only public rates from PowerShell, run the following from the repository root.

```powershell
$env:AGENT_TEMPDIRECTORY = [System.IO.Path]::GetTempPath()
python -B pipelines/scripts/cost.py
Get-Content (Join-Path $env:AGENT_TEMPDIRECTORY cost.md)
```
