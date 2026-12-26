# Shared AI platform on AKS

Use the [Azure DevOps setup guide](docs/setup.md) to configure the shared `sc-dev` service connection and a single `dev` environment with an exclusive lock. The infrastructure Terraform root is [terraform/platform](terraform/platform). Edit [variables.yml](environments/dev/variables.yml) for Azure IDs, names, regions, networking and capacity. The infrastructure pipeline defaults to Kubernetes 1.36.6. Set `aksVersion` to override it with an exact GA patch supported in North Europe.

## Run the sandbox

| Goal | Pipeline | Selection |
|---|---|---|
| Create or verify Terraform storage | [terraform-bootstrap](pipelines/terraform-bootstrap.yml) | Run `plan`, then `apply` |
| Preview changes and monthly cost | [terraform-infra](pipelines/terraform-infra.yml) | `plan` |
| Deploy the platform | terraform-infra | `apply` |
| Pause or resume AKS | [cluster-lifecycle](pipelines/cluster-lifecycle.yml) | `stop` or `start` |
| Delete dev and keep Terraform storage | terraform-infra | `destroy` |
| Delete dev and both Terraform states | terraform-infra | `destroy` with **Include backend** |

**Apply and destroy run without a second prompt.** Apply creates a fresh plan and can replace resources. Full teardown deletes both resource groups, registry images and state history. Keep backups outside the sandbox. To rebuild, restore the [first-run permissions](docs/setup.md#terraform-owns-both-resource-groups) and start with bootstrap.

Stopping AKS leaves billable resources in place. See [shutdown and session expiry](docs/lifecycle.md), [costs and teardown](docs/provisioning.md), [architecture](docs/foundation.md) and [requirements](REQUIREMENTS.md).

## Validate locally

CI checks formatting and runs the Python and Terraform tests. Bootstrap and infrastructure deployments run `terraform validate` after initializing their respective roots. Infrastructure also runs Azure preflight checks.

From a clean checkout with Python 3.11+, Terraform 1.14.6 on PATH and PowerShell 7.3 or later, run the same checks as CI.

```powershell
pwsh -NoProfile -File ./pipelines/validate.ps1
```

Python needs the Europe/Amsterdam time zone database. On Windows, install the tzdata package if missing with `python -m pip install tzdata`. The first initialization downloads locked AzureRM 4.64.0 packages. No Azure login, backend, kubeconfig or subscription values are needed.
