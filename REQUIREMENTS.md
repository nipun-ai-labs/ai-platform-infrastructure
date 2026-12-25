# Enterprise AI platform requirements for shared AKS

**Status** Draft for implementation · AKS only · Shared development environment · CPU only

Build one reusable AKS cluster for Nipun AI Labs. A developer must be able to onboard another application by adding a namespace policy and deploying from its own GitHub repository, without creating an additional cluster or changing the lifecycle of existing applications.

**Core sandbox requirement.** An operator must be able to remove the entire disposable dev platform in one manual Azure Pipelines run, including the Terraform backend when explicitly selected. Keep the default action plan. Normal infrastructure destroy preserves the backend. No approval gate or external ticket is required. Verify dev removal before deleting state storage. Support rebuilding from the repository.

## 1. Ownership and scope

| Owner | Responsibilities |
| --- | --- |
| ai-platform-infrastructure | Terraform state bootstrap, Azure resources, federated access, namespace policies, shared cluster start, stop and teardown |
| Application repositories | Build, scan, sign and publish images, deploy namespaced workloads, run tests and roll back their own releases |
| Azure DevOps project nipun-ai-labs | Run YAML pipelines from GitHub, protect service connections and environments, retain deployment evidence |

Use Azure Pipelines exclusively for this project. Exclude GPUs, CUDA, vLLM, production availability guarantees, public application ingress and managed observability from the first release. AKS is the sole supported deployment target. Exclude local clusters, local deployment scripts and compatibility tests. CI may validate rendered manifests without a cluster. Use synthetic data only. Treat cluster shutdown as downtime for every consumer.

## 2. Terraform baseline

| Setting | Initial value |
| --- | --- |
| Environment and region | dev, westeurope |
| Shared resource group | rg-ai-labs-dev |
| Cluster | aks-ai-labs-dev, AKS Free tier |
| Linux system pool | Two Standard_D4ds_v4 nodes with 128 GiB ephemeral OS disks, fixed size, application scheduling enabled |
| Network | vnet-ai-labs-dev, dedicated subnet, Azure CNI Overlay with enforced network policies |
| Registry | One ACR Basic, preferred name acrnipunailabsdev, verify global uniqueness |
| State | rg-ai-labs-tfstate, Standard LRS storage, private blob container tfstate, key platform/dev.tfstate |
| Cost target | €20–30 per month assuming 20 running hours, subject to price verification |

- Validate the intended tenant, subscription, resource providers, VM availability, regional and DDSv4 quotas, supported Kubernetes version, subnet size and non-overlapping address ranges before apply. Verify eight free vCPUs for provisioning and capacity for the configured upgrade surge. With one surge node, plan for twelve. Verify ephemeral OS disk support and temporary storage capacity. Treat all node-local data as disposable and test model rehydration after restart. Never substitute a different region or SKU silently.
- Use managed identities, Entra authentication, Azure RBAC, an OIDC issuer and workload identity. Disable local AKS accounts and registry admin credentials. Grant image pulls to the kubelet identity. Match registry roles to the configured registry permission mode.
- Document how hosted Ubuntu agents reach the AKS management API, ACR and state storage. Distinguish management access from workload exposure. Provide supported outbound connectivity and itemize its cost. Avoid dedicated NAT, private endpoints, premium services and additional pools by default.
- Bootstrap state independently. Use Entra data-plane access, native blob locking, versioning and recovery settings. Document first-run state migration and recovery. Preserve backend resources through normal teardown. Pin tool and provider versions and commit the provider lock file.
- Publish a small, non-sensitive deployment contract containing cluster name, resource group, registry login server, namespace and region. Application pipelines must never require state access, kubeconfig artifacts or administrator credentials.

## 3. Application onboarding

Provision the following six application namespaces in the first platform release. Applications release independently when ready. Reserve monitoring for optional platform services. No application may use default or a system namespace.

| Namespace | GitHub repository | Workload |
| --- | --- | --- |
| inference | kubernetes-ai-inference | CPU model server |
| gateway | enterprise-ai-gateway | LiteLLM and model access policies |
| agents | agent-runtime-lab | Agent API and tools |
| evaluation | llm-evaluation-platform | Evaluation API and benchmark Jobs |
| meal-api | ai-meal-intelligence-coach | Meal Coach backend |
| meal-web | ai-meal-frontend | Web frontend and same-origin API proxy |

### Namespace provisioning and ownership

- Maintain one declarative entry per application under `kubernetes/tenants/`. Require owner, repository, namespace, deployment principal, runtime service account, image repository, identity bindings, allowed flows, quota and default limits. Validate duplicate names, missing limits, wildcard grants and references to unknown tenants in CI.
- Generate each Namespace, ResourceQuota, LimitRange, role bindings, restricted Pod Security Admission labels and NetworkPolicies from reusable templates. Enforce CPU, memory, ephemeral storage and pod count budgets. Validate aggregate resource requests against allocatable capacity after system reservations and rollout overhead. Protect core system services from noisy workloads.
- Give each repository a separate namespace-scoped deployment principal and use the shared `dev` Azure DevOps environment. Route privileged dev Azure operations through a protected platform workflow using the shared service connection. Restrict its pipeline to deploying, testing and rolling back workloads inside its namespace. Deny namespace creation, policy changes, RBAC administration, cluster lifecycle actions and access to other tenants. Enforce these restrictions across Azure and Kubernetes permissions.
- Separate runtime and deployment identities. Bind workload identity only to approved service accounts. Scope Key Vault secret access per application as needed. Prevent workloads selecting unauthorized service accounts. Keep secrets out of Terraform outputs, Git and logs.
- Allow only approved registry repositories and immutable digests through admission policy. Require verified release provenance before deployment. Scope publish rights per repository where supported, otherwise use a protected publishing pipeline that enforces repository ownership. Never distribute shared registry write credentials.
- Adding a seventh application must require only a reviewed tenant entry, permissions and its own application pipeline. Removing an entry must trigger a data retention review before deletion.

### Network and application contracts

Default-deny ingress and egress in each application namespace. Permit DNS and explicitly reviewed dependencies. Select both the source namespace and workload labels for allowed callers. Enforce both ingress and egress rules. Record actual service names and ports before enabling each flow.

| Caller | Approved destination | Conditions |
| --- | --- | --- |
| meal-web | meal-api | Server-side reverse proxy for /api. Browser clients never need cluster DNS. |
| meal-api | gateway | Authenticated model requests |
| agents and evaluation | gateway | Separate credentials and per-client budgets |
| gateway | inference | Internal HTTP to llm on TCP 8080 |
| Platform monitoring | Approved metrics ports | Only when enabled |

Document database and external provider access separately, including the enforcement mechanism for outbound destinations. Do not assume basic NetworkPolicy can filter DNS names. Require application authentication for shared APIs. Keep services internal and use authorized port forwarding for development. Block workloads creating public load balancers, NodePorts or ingress routes. Avoid logging prompt or meal content.

Each consumer supplies its own container image, probes, resource requests, configuration, migration procedure where needed, and AKS manifests. Verify Azure Functions hosting dependencies for the agent and meal APIs before declaring them deployable. Keep databases outside the default platform scope. Document storage, backup and restart behaviour for any stateful dependency.

**First consumer contract.** The [inference base](https://github.com/nipun-ai-labs/kubernetes-ai-inference/blob/main/deploy/base/platform.yaml) includes a Namespace resource. The application team must exclude it in the AKS CPU overlay because the platform owns the namespace. Start the overlay from the base, avoiding the GPU patch. Preserve the deployment and service name `llm`, internal endpoint `http://llm.inference.svc.cluster.local:8080/v1/chat/completions`, alias `qwen` and existing integrity checks. Require approved ACR digests. Allow for one CPU replica requesting 500m and 1 GiB with limits of 2 CPU and 2 GiB, plus init-container and ephemeral storage needs. Verify the rendered manifest fits the namespace quota before rollout.

## 4. Azure DevOps delivery

Store YAML under `pipelines/` with common steps in `pipelines/templates/`. Use one federated Azure Resource Manager service connection for dev across projects. Restrict its use to named protected pipelines. Use a single `dev` environment without approval gates and keep the shared Azure identity out of application-controlled jobs. Document exact scopes, one-time role grants and environment checks. Keep deployment credentials unavailable to pull requests.

| Pipeline | Trigger | Required behaviour |
| --- | --- | --- |
| ci-validation.yml | PR and main | Terraform fmt, offline backend initialization, validate, policy checks and rendered Kubernetes validation without Azure credentials |
| terraform-bootstrap.yml | Manual, default plan | Plan, apply or explicitly decommission state storage after dev teardown |
| terraform-infra.yml | Manual, default plan | Preflight, cost report, plan and automatically execute the checked plan for an explicitly selected apply or destroy |
| cluster-verify.yml | Manual | Verify AKS, image pulls and internal exposure independently |
| cluster-configuration.yml | Manual after provisioning or policy updates | Validate context, diff and apply namespaces and policies, test authorization and network isolation |
| cluster-lifecycle.yml | Manual status/start/stop and scheduled stop | Verify power state, coordinate with deployments, report residual costs and failures |

- Restrict privileged runs to reviewed main commits. Use no manual approval checks in dev. Configure any future production approvals on the prod environment outside YAML. Reject stale, altered or mismatched plans. Limit sensitive plan retention and access. Never publish raw state or credentials.
- Serialize conflicting operations across repositories using a common protected resource with an exclusive lock. Recheck state after acquiring the lock. A scheduled stop must defer during active releases, retry and alert if unsuccessful. Do not rely on Terraform locking alone for application coordination.
- Block routine applies that would replace the cluster or delete the registry, namespaces or persistent data. Require a reviewed migration or explicit destructive workflow. Report affected applications and resources automatically. Keep anything needed for recovery outside the sandbox. Stop is the normal end-of-session action.

## 5. Personal cost controls

Estimate EUR costs before provisioning using current Azure retail rates. Include worker compute, retained disks, networking, registry, state storage and any paid pipeline capacity. Show 20-hour, stopped and always-on scenarios. Warn without blocking dev execution above €30 or when any item is unpriced. Budget notifications at 50%, 80% and 100% are alerts only.

Schedule daily stop at 20:00 Europe/Amsterdam, including daylight-saving changes and days without commits. Test winter and summer schedules. Never start automatically. Provide an optional three-hour session expiry independent of the laptop and without holding a build agent open. Document ongoing charges after stop and confirm shutdown using Azure power state.

## 6. Implementation sequence and acceptance

1. **Foundation** — Deliver `terraform/bootstrap/`, `terraform/modules/`, `terraform/environments/dev/`, example inputs, CI and a one-time Azure DevOps setup guide. Demonstrate credential-free PR checks.
2. **Provisioning** — Deliver validated plan, cost breakdown, apply and lifecycle workflows. Verify exactly one CPU cluster and registry, working image pulls, and a second plan with no unintended changes.
3. **Isolation** — Deliver `kubernetes/` policies and onboarding instructions. Prove an inference deployer can update its Deployment but cannot create namespaces, change quotas, read another namespace's secrets or stop AKS.
4. **Integration** — Use the application pipeline to deploy approved CPU images and run its existing smoke test with an explicit AKS context. Verify a nonempty completion, no public endpoint and recovery after stop/start. Verify independent rollout and rollback in all six namespaces using disposable test workloads where application images are unavailable. Record test workload results separately from actual application releases.
   - Prove gateway-to-inference and meal-web-to-meal-api access works. Prove meal-web cannot call inference directly and evaluation cannot read meal data.
   - Reject an over-quota pod, a privileged pod and an unauthorized public Service. Demonstrate that rolling back one application leaves the other deployments unchanged.
   - Capture rollout history, resource pressure, restart counts, request errors and latency per namespace. Document alert ownership, retention and any additional costs.
   - Track upgrades, shared outages and recovery in a platform runbook. Test adding and removing a disposable tenant without replacing AKS or ACR.
5. **Operations** — Demonstrate shutdown, failed deployment recovery and cost reporting. Review a destroy plan that preserves state storage. Test explicit full teardown and rebuild as a separate sandbox operation.

Document architecture, prerequisites, federated identity setup, backend recovery, onboarding, lifecycle, troubleshooting and teardown under `docs/`. Provide PowerShell 7 commands for Windows users. Record commit, tool versions, test results and outstanding live checks. Distinguish offline validation from live Azure evidence. Never provision paid resources as part of drafting or validating these requirements.

## Implementation references

- [AKS multi-tenancy and isolation](https://learn.microsoft.com/en-us/azure/aks/concepts-multi-tenancy)

- [AKS system node pools](https://learn.microsoft.com/en-us/azure/aks/use-system-pools)
- [Terraform AzureRM backend and Azure DevOps OIDC](https://developer.hashicorp.com/terraform/language/backend/azurerm)
- [Azure Pipelines approvals and checks](https://learn.microsoft.com/en-us/azure/devops/pipelines/process/approvals?view=azure-devops)
- [Azure retail prices API](https://learn.microsoft.com/en-us/rest/api/cost-management/retail-prices/azure-retail-prices)
