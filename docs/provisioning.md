# Milestone 2B provisioning

The [bootstrap pipeline](../pipelines/terraform-bootstrap.yml) and [infrastructure pipeline](../pipelines/terraform-infra.yml) run manually on protected main. Bootstrap and apply can create billable resources. The last 20-hour estimate was €34.52 before variable costs, above the €30 target. Use plan first to inspect costs before committing to deployment.

## Before the first run

1. Complete [Azure DevOps setup](setup.md), including branch protection, job permissions and the exclusive dev lock. Create the pipelines from their matching YAML files under `pipelines/`.
2. Review [dev configuration](../terraform/environments/dev/variables.yml). The infrastructure pipeline defaults to Kubernetes 1.36.6. Set `aksVersion` to override it with an exact GA patch supported in North Europe. An empty `connected_ranges` list assumes no connected networks. Set pipeline cost to zero only for confirmed free capacity.
3. Restrict run logs and artifacts to authorized operators. Share only the individual deployment contract for each application.

## Run pipeline options

Both pipelines have one Terraform action selector. The default is `plan`. Choosing `apply` or `destroy` starts execution after automated checks without a manual approval. No run reuses a saved plan from an earlier run.

| Action | terraform-bootstrap | terraform-infra |
| --- | --- | --- |
| plan | Preview state infrastructure without applying or migrating | Preview changes to dev |
| apply | Create or validate the backend and migrate first-run state | Run Terraform apply with automatic approval |
| destroy | Permanently decommission the backend after dev teardown | Remove dev infrastructure and optionally the backend |

Only infrastructure destroy uses the Include backend checkbox. It defaults to off. Plan and apply ignore the checkbox.

## Execution order

1. Queue terraform-bootstrap manually. The first apply creates the protected state resource group and storage and migrates local state to the empty bootstrap key using Entra. A repeat run checks the remote inventory, allows creation of the isolated session container as the sole additive upgrade and requires a clean final plan. An existing account with missing state stops the run. Follow the [recovery procedure](setup.md) for interrupted creation.
2. Run terraform-infra with the default plan action after assigning sc-dev container access. Review the cost artifact, preflight and Terraform console diff. The first plan should show creation of the dev group. A plan-only run never authorizes execution.
3. Select **apply** to run Terraform with automatic approval. Terraform creates a fresh plan and can replace or delete resources. Review **plan** before applying. Start existing clusters before planning or applying updates.
4. After apply, the pipeline publishes one deployment contract per namespace. Run **plan** again to check for drift. Test image pulls separately during application integration.
5. Save the build URL, commit, version logs, cost report and plan results. Configure [lifecycle automation](lifecycle.md) and assign a shutdown owner before provisioning.
6. Select **destroy** to remove dev. The job checks state ownership, lists affected namespaces and runs Terraform destroy. Select **Include backend** only for a full reset.

Both pipelines use the same [bootstrap steps](../pipelines/templates/bootstrap.yml) for backend deletion. Each pipeline runs a single deployment job under the dev lock. Infrastructure actions run directly against the remote backend. No infrastructure plan files are saved, uploaded or reused.

## Final backend decommission

For a full reset, select **destroy** and **Include backend** on terraform-infra. This runs both deletions under one dev lock. Dev deletion must succeed and the dev group and tracked resources must be gone before backend deletion begins. If only storage remains, select **destroy** on terraform-bootstrap.

Keep the backend dedicated to this sandbox. Preserve any data you need elsewhere first. Check for unrelated file shares, queues, tables, old versions and snapshots. Stop other writers and ensure sc-dev has the bootstrap deletion and blob permissions. The pipeline does not delete your Azure DevOps project, service connection, GitHub repositories or subscription. To rebuild after a full reset, restore first-run grants and run bootstrap apply followed by infrastructure apply.

The job checks the dev group is absent, any remaining dev state has no resources, and the backend group, containers and current blobs match expectations. It rejects active leases and leftover plan blobs. It pulls bootstrap state into an isolated temporary local Terraform root on the agent because a backend cannot record its own deletion. The job checks the six planned deletion targets, rechecks inventory and state under the dev lock, and applies the saved delete-only plan. The normal root retains prevent_destroy. Losing the storage account also removes access to both states, versions and session data. Soft delete is not an external backup. On partial failure, inspect Azure inventory and restore from the external backup before retrying.

## Node storage and restart checks

Each [Standard_D4ds_v4](https://learn.microsoft.com/en-us/azure/virtual-machines/sizes/general-purpose/ddsv4-series) has 150 GiB of temporary storage. Preflight requires advertised ephemeral OS support and space for the configured 128 GiB disk. Never use node-local files for durable data. Rehydrate models and caches from an approved source and verify integrity and readiness after restart. Before rollout, verify AKS accepts the SKU and disk combination in North Europe, then test stop/start and a cold image pull. Review any existing pool change for replacement before applying.

## Interpretation

Confirm AKS accepts a single system node before rollout. A node outage interrupts all workloads. Capacity checks require 8 free regional and DDSv4 cores for a fresh deployment including surge. For a matching running pool, the check credits existing nodes and still reserves headroom for surge. Quota checks cannot guarantee hardware availability. Name availability does not prove Terraform ownership. Confirm existing resource IDs against state before importing. Backend access is checked during initialization.

The [Azure Retail Prices API](https://learn.microsoft.com/en-us/rest/api/cost-management/retail-prices/azure-retail-prices) supplies public EUR consumption rates. The model uses a 730-hour month and prices two Linux workers for 0, 20 or 730 hours. Ephemeral OS storage is included in compute. It assumes an outbound load balancer, one IPv4 address, Basic ACR and configured blob storage usage all month. Verify disk placement and actual billable network rules after provisioning. Unknown or ambiguous rates stay unpriced. Usage charges for transfer, processed data, transactions and old versions require manual review.

The cost estimate is advisory. Missing configured rates and a 20-hour subtotal above the configured threshold generate separate warnings. Usage exclusions appear in the report. Estimation and publication failures do not block Terraform.

## Local checks

With Python 3.11+, PowerShell 7.3+ and Terraform 1.14.6 on PATH, run the README validation command. Tests use synthetic inputs and the actual environment YAML. To query only public rates from PowerShell, run the following from the repository root.

```powershell
$env:AGENT_TEMPDIRECTORY = [System.IO.Path]::GetTempPath()
python -B pipelines/scripts/cost.py
Get-Content (Join-Path $env:AGENT_TEMPDIRECTORY cost.md)
```
