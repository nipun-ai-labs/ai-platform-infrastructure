# Shared AI platform infrastructure requirements

**Status** Draft for implementation · Development only · CPU only

Build one reusable AKS cluster for Nipun AI Labs. A developer must be able to onboard another application by adding a namespace policy and deploying from its own GitHub repository, without creating an additional cluster or changing the lifecycle of existing applications.

## 1. Ownership and scope

| Owner | Responsibilities |
| --- | --- |
| ai-platform-infrastructure | Terraform state bootstrap, Azure resources, federated access, namespace policies, shared cluster start, stop and teardown |
| Application repositories | Build, scan, sign and publish images, deploy namespaced workloads, run tests and roll back their own releases |
| Azure DevOps project nipun-ai-labs | Run YAML pipelines from GitHub, protect service connections and environments, retain deployment evidence |

Use Azure Pipelines exclusively for this project. Exclude GPUs, CUDA, vLLM, production availability guarantees, public application ingress and managed observability from the first release. Preserve local kind workflows. Use synthetic data only. Treat cluster shutdown as downtime for every consumer.

## 2. Terraform baseline

| Setting | Initial value |
| --- | --- |
| Environment and region | dev, westeurope |
| Shared resource group | rg-ai-labs-dev |
| Cluster | aks-ai-labs-dev, AKS Free tier |
| Linux system pool | Two Standard_D4s_v5 nodes, fixed size, application scheduling enabled |
| Network | vnet-ai-labs-dev, dedicated subnet, Azure CNI Overlay with enforced network policies |
| Registry | One ACR Basic, preferred name acrnipunailabsdev, verify global uniqueness |
| State | rg-ai-labs-tfstate, Standard LRS storage, private blob container tfstate, key platform/dev.tfstate |
| Cost target | €20–30 per month assuming 20 running hours, subject to price verification |

- Validate the intended tenant, subscription, resource providers, VM availability, regional and DSv5 quotas, supported Kubernetes version, subnet size and non-overlapping address ranges before apply. Verify eight free vCPUs for provisioning and capacity for the configured upgrade surge. With one surge node, plan for twelve. Never substitute a different region or SKU silently.
- Use managed identities, Entra authentication, Azure RBAC, an OIDC issuer and workload identity. Disable local AKS accounts and registry admin credentials. Grant image pulls to the kubelet identity. Match registry roles to the configured registry permission mode.
- Document how hosted Ubuntu agents reach the AKS management API, ACR and state storage. Distinguish management access from workload exposure. Provide supported outbound connectivity and itemize its cost. Avoid dedicated NAT, private endpoints, premium services and additional pools by default.
- Bootstrap state independently. Use Entra data-plane access, native blob locking, versioning and recovery settings. Document first-run state migration and recovery. Preserve backend resources through normal teardown. Pin tool and provider versions and commit the provider lock file.
- Publish a small, non-sensitive deployment contract containing cluster name, resource group, registry login server, namespace and region. Application pipelines must never require state access, kubeconfig artifacts or administrator credentials.

## 3. Application onboarding

Maintain a version-controlled namespace inventory with owner, deployment principal, resource quota, default limits and permitted network flows. Enable inference first. Add other entries when their workloads are ready.

| Namespace | Consumer |
| --- | --- |
| inference | kubernetes-ai-inference |
| gateway | enterprise-ai-gateway |
| agents | agent-runtime-lab |
| evaluation | llm-evaluation-platform |
| meal-coach | ai-meal-intelligence-coach and ai-meal-frontend, one shared trust boundary |
| monitoring | Optional shared monitoring |

Apply namespaces, ResourceQuota, LimitRange, restricted pod security and least-privilege deployment permissions through the platform pipeline. Start with default-deny ingress and egress for application namespaces. Allow cluster DNS and explicitly reviewed dependencies. Permit gateway pods to call the inference service over TCP 8080 when gateway is onboarded. Test allowed and denied flows. Ensure namespace labels and RBAC remain platform-controlled.

**First consumer contract.** The [inference base](https://github.com/nipun-ai-labs/kubernetes-ai-inference/blob/main/deploy/base/platform.yaml) includes a Namespace resource. The application team must exclude it in the AKS CPU overlay while retaining it for local kind. Start the overlay from the base, avoiding the GPU patch. Preserve the deployment and service name `llm`, internal endpoint `http://llm.inference.svc.cluster.local:8080/v1/chat/completions`, alias `qwen` and existing integrity checks. Require approved ACR digests. Allow for one CPU replica requesting 500m and 1 GiB with limits of 2 CPU and 2 GiB, plus init-container and ephemeral storage needs. Verify the rendered manifest fits the namespace quota before rollout.

## 4. Azure DevOps delivery

Store YAML under `pipelines/` with common steps in `pipelines/templates/`. Use federated Azure Resource Manager service connections. Separate infrastructure, platform configuration, lifecycle and application permissions. Restrict each connection to named pipelines. Document exact scopes, one-time role grants and environment checks. Keep deployment credentials unavailable to pull requests.

| Pipeline | Trigger | Required behaviour |
| --- | --- | --- |
| ci-validation.yml | PR and main | Terraform fmt, offline backend initialization, validate, policy checks and rendered Kubernetes validation without Azure credentials |
| terraform-bootstrap.yml | Manual | Create or validate state storage with separate authorization and recovery instructions |
| terraform-infra.yml | Manual, default plan | Preflight, cost report, plan, approval, apply reviewed plan or separately approved destroy |
| cluster-configuration.yml | Manual after provisioning or policy updates | Validate context, diff and apply namespaces and policies, test authorization and network isolation |
| cluster-lifecycle.yml | Manual status/start/stop and scheduled stop | Verify power state, coordinate with deployments, report residual costs and failures |

- Restrict privileged runs to reviewed main commits. Protect apply and destroy with separate Azure DevOps environment approvals outside YAML. Reject stale, altered or mismatched plans. Limit sensitive plan retention and access. Never publish raw state or credentials.
- Serialize conflicting operations across repositories using a common protected resource with an exclusive lock. Recheck state after acquiring the lock. A scheduled stop must defer during active releases, retry and alert if unsuccessful. Do not rely on Terraform locking alone for application coordination.
- Block routine applies that would replace the cluster or delete the registry, namespaces or persistent data. Require a reviewed migration or explicit destructive workflow. Inventory affected applications and backups before teardown. Stop is the normal end-of-session action.

## 5. Personal cost controls

Estimate EUR costs before provisioning using current Azure retail rates. Include worker compute, retained disks, networking, registry, state storage and any paid pipeline capacity. Show 20-hour, stopped and always-on scenarios. Flag unpriced items and require explicit review above €30 or when the estimate is incomplete. Budget notifications at 50%, 80% and 100% are alerts only.

Schedule daily stop at 20:00 Europe/Amsterdam, including daylight-saving changes and days without commits. Test winter and summer schedules. Never start automatically. Provide an optional three-hour session expiry independent of the laptop and without holding a build agent open. Document ongoing charges after stop and confirm shutdown using Azure power state.

## 6. Implementation sequence and acceptance

1. **Foundation** — Deliver `terraform/bootstrap/`, `terraform/modules/`, `terraform/environments/dev/`, example inputs, CI and a one-time Azure DevOps setup guide. Demonstrate credential-free PR checks.
2. **Provisioning** — Deliver reviewed plan, cost breakdown, apply and lifecycle workflows. Verify exactly one CPU cluster and registry, working image pulls, and a second plan with no unintended changes.
3. **Isolation** — Deliver `kubernetes/` policies and onboarding instructions. Prove an inference deployer can update its Deployment but cannot create namespaces, change quotas, read another namespace's secrets or stop AKS.
4. **Integration** — Use the application pipeline to deploy approved CPU images and run its existing smoke test with an explicit AKS context. Verify a nonempty completion, no public endpoint and recovery after stop/start. Add a second test namespace without recreating shared resources.
5. **Operations** — Demonstrate shutdown, failed deployment recovery and cost reporting. Review a destroy plan that preserves state storage. Execute destruction only with separate explicit authorization.

Document architecture, prerequisites, federated identity setup, backend recovery, onboarding, lifecycle, troubleshooting and teardown under `docs/`. Provide PowerShell 7 commands for Windows users. Record commit, tool versions, test results and outstanding live checks. Distinguish local validation from live Azure evidence. Never provision paid resources as part of drafting or validating these requirements.

## Implementation references

- [AKS system node pools](https://learn.microsoft.com/en-us/azure/aks/use-system-pools)
- [Terraform AzureRM backend and Azure DevOps OIDC](https://developer.hashicorp.com/terraform/language/backend/azurerm)
- [Azure Pipelines approvals and checks](https://learn.microsoft.com/en-us/azure/devops/pipelines/process/approvals?view=azure-devops)
- [Azure retail prices API](https://learn.microsoft.com/en-us/rest/api/cost-management/retail-prices/azure-retail-prices)
