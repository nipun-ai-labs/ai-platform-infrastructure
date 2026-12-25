# Shared AI platform on AKS

Milestone 1 defines the dev infrastructure and credential-free Azure Pipelines validation. [Milestone 2B](docs/provisioning.md) adds manual backend bootstrap, EUR cost reporting, reviewed dev plans and acceptance checks. Privileged runs require external Azure DevOps approval and lock configuration. No resources are provisioned by CI.

- [Milestone 2C – cluster start, stop and session expiry](docs/lifecycle.md)
- [Requirements and milestones](REQUIREMENTS.md)
- [Azure DevOps setup and backend recovery](docs/setup.md) — one federated `sc-dev` connection configured in [dev-variables.yml](pipelines/templates/dev-variables.yml)
- [Architecture and validation evidence](docs/foundation.md)

Terraform creates both resource groups. The bootstrap root protects the state group across dev teardown. The dev root owns the cluster group. See [first-run permissions](docs/setup.md#terraform-owns-both-resource-groups).

Edit [dev variables](terraform/environments/dev/variables.yml) to configure Azure resource names and backend settings for both Terraform roots. See the setup guide for backend generation.

From a clean checkout with Python 3.11+, Terraform 1.14.6 on PATH and PowerShell 7.3 or later, run the same checks as CI.

```powershell
pwsh -NoProfile -File ./pipelines/validate.ps1
```

Python needs the Europe/Amsterdam time zone database. On Windows, install the tzdata package if missing with `python -m pip install tzdata`. The first initialization downloads locked AzureRM 4.64.0 packages. No Azure login, backend, kubeconfig or subscription values are needed.
