# Shared AI platform on AKS

Milestone 1 defines the dev infrastructure and credential-free Azure Pipelines validation. [Milestone 2B](docs/provisioning.md) adds manual backend bootstrap, EUR cost reporting, direct Terraform actions and deployment contracts. All dev deployment jobs use one `dev` environment with an exclusive lock and no manual approvals. Selecting apply or destroy executes that action after automated checks. No resources are provisioned by CI.

- [Milestone 2C – cluster start, stop and session expiry](docs/lifecycle.md)
- [Requirements and milestones](REQUIREMENTS.md)
- [Azure DevOps setup and backend recovery](docs/setup.md) — one federated `sc-dev` connection for bootstrap, infrastructure and cluster lifecycle
- [Architecture and validation evidence](docs/foundation.md)

## Bring down the sandbox

In **platform-terraform-infra**, select **destroy**. Leave **Include backend** off to retain Terraform storage for the next build. To retire the whole sandbox in one run, also check **Include backend**. This deletes AKS, ACR images, the dev network and both resource groups, including the Terraform states. There is no second prompt. See [teardown and rebuild](docs/provisioning.md#final-backend-decommission).

For a short break, use **stop** in platform-cluster-lifecycle. Retained resources still incur costs. For a fresh build run bootstrap apply followed by infrastructure apply. See [first-run permissions](docs/setup.md#terraform-owns-both-resource-groups).

Edit [dev variables](terraform/environments/dev/variables.yml) to configure Azure resource names and backend settings for both Terraform roots. See the setup guide for backend generation.

CI checks formatting and runs the Python and Terraform tests. Bootstrap and infrastructure deployments run `terraform validate` after initializing their respective roots. Infrastructure also runs Azure preflight checks.

From a clean checkout with Python 3.11+, Terraform 1.14.6 on PATH and PowerShell 7.3 or later, run the same checks as CI.

```powershell
pwsh -NoProfile -File ./pipelines/validate.ps1
```

Python needs the Europe/Amsterdam time zone database. On Windows, install the tzdata package if missing with `python -m pip install tzdata`. The first initialization downloads locked AzureRM 4.64.0 packages. No Azure login, backend, kubeconfig or subscription values are needed.
