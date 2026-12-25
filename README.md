# Shared AI platform on AKS

Milestone 1 defines the dev infrastructure and credential-free Azure Pipelines validation. No resources are provisioned by CI.

- [Requirements and milestones](REQUIREMENTS.md)
- [Azure DevOps setup and backend recovery](docs/setup.md)
- [Architecture and validation evidence](docs/foundation.md)

From a clean checkout with Terraform 1.14.6 on PATH and PowerShell 7.3 or later, run the same checks as CI.

```powershell
pwsh -NoProfile -File ./pipelines/validate.ps1
```

The first initialization downloads locked AzureRM 4.64.0 packages. No Azure login, backend, kubeconfig or subscription values are needed.
