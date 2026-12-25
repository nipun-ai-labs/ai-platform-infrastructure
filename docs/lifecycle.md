# Shared AKS lifecycle

Stopping the cluster interrupts every application. Coordinate with tenant owners and finish release or rollback work first. Stop is the normal end-of-session action. The pipeline never starts AKS on a schedule.

## One-time setup

1. Run the approved [bootstrap workflow](provisioning.md). It manages a private session container in the existing storage account. For an existing backend the only permitted upgrade is adding that container. Review any other differences separately.
2. Create the [cluster-lifecycle pipeline](../pipelines/cluster-lifecycle.yml) from GitHub in nipun-ai-labs. Set expectedTenantId and expectedSubscriptionId as protected GUID variables. Disable queue overrides, restrict queue access to platform operators and allow only protected refs/heads/main on the connection and environment.
3. Create sc-power with [workload identity federation](setup.md). Authorize only cluster-lifecycle. Once the cluster exists, scope a custom role to its ARM ID with actions `Microsoft.ContainerService/managedClusters/read`, `Microsoft.ContainerService/managedClusters/start/action` and `Microsoft.ContainerService/managedClusters/stop/action`. Grant Storage Blob Data Contributor only at the backend storage account ID followed by `/blobServices/default/containers/cluster-sessions` using the session_container value in [variables.yml](../terraform/environments/dev/variables.yml). No access to either Terraform container, kubeconfig or application data is required. Reassign cluster-scoped permissions after recreation.
4. Configure the **exclusive lock** on dev-lock outside YAML. Authorize this pipeline and require every infrastructure, configuration and application release stage to use the same environment with sequential lock behavior. Keep manual approval checks on apply and destroy environments. A human approval on dev-lock would block unattended shutdown. The lifecycle job waits for the release, then reads power state again.
5. Remove UI schedules that override YAML. Check scheduled runs on main. In Azure DevOps project notifications, subscribe the platform operator team to failed and canceled cluster-lifecycle builds. Test notification delivery. Assign someone to investigate a missed run, blocked lock or agent outage. A skipped or never-queued run may need separate monitoring. Disable the schedule during intentional teardown and re-enable it after rebuild.

## Operator actions

| Run parameter | Effect |
|---|---|
| status (default) | Read Azure power and provisioning state. |
| start | Manually start or renew the current session. A new run supersedes older session timers. |
| start with expireAfterThreeHours | After confirmed startup, wait 180 minutes in an agentless server job, reacquire dev-lock and stop only the matching session. |
| stop | Shut down the shared cluster and confirm Stopped. An already stopped cluster succeeds without a second request. |

Use the Azure DevOps Run pipeline UI. Keep timed runs active. Canceling a timed run cancels its pending expiry, so queue stop explicitly if needed. The timer holds no build agent or deployment lock. Azure queues and active releases can delay shutdown. Only lifecycle start operations update the session marker. Avoid out-of-band starts, which bypass renewal. The marker contains the control identity principal ID and pipeline run ID. Normal and scheduled stop do not depend on marker storage.

Azure Pipelines schedules use UTC. Both 18:00 and 19:00 UTC run daily with always enabled, including days without commits. The script converts the scheduled instant using Europe/Amsterdam. Only the slot corresponding to 20:00 local time issues stop. The other exits without a power request. A release can defer execution past the hour. A slot delayed by twelve hours or more fails for manual review. Daily stop takes precedence over an active timed session. An explicit start after that stop can run past midnight, so enable expiry or stop it manually.

## Failure and cost checks

The task polls every 20 seconds for up to 60 observations. It waits during transitions and requires the requested power state with successful provisioning. The pipeline retries the task once, starting with a fresh Azure read. When shutdown fails, investigate immediately. Check dev-lock holders, Azure Activity Log, provisioning state, role scope and agent availability. Avoid canceling a release to force a stop. If Azure is still running after the issue is resolved, queue stop again and confirm the result. For blocked starts check regional capacity and quota. Never change SKU or region automatically.

Read-only PowerShell 7 check with an authorized Azure CLI session from the repository root:

```powershell
$names = 'jsonencode(yamldecode(file("dev/variables.yml")).platform)' |
    terraform -chdir=terraform/environments console -no-color |
    ConvertFrom-Json | ConvertFrom-Json
az account show --query '{subscription:id,tenant:tenantId}' -o table
az aks show -g $names.resource_group -n $names.cluster --query '{power:powerState.code,provisioning:provisioningState}' -o table
```

Status and shutdown runs attempt a bounded public EUR pricing refresh. Review the stopped column. ACR, public IPv4, load balancer, blob storage and retained versions can still cost money. A failed price lookup never blocks a stop. After restart verify both nodes, image pulls, cold model rehydration and smoke tests before resuming releases. Node-local data is disposable.

## Acceptance evidence

Record the main commit, pipeline IDs, start and stop times, Azure state, cost report and operator notification results. Verify a release holding dev-lock defers stop, then confirm shutdown after release. Test a timer superseded by a new manual start and a separate uninterrupted expiry. Check both daily slots and a no-commit day. Local unit tests cover winter, summer, both DST transitions, delayed execution, idempotency, superseded timers and timeouts. They provide no live Azure evidence.

References include [scheduled triggers](https://learn.microsoft.com/en-us/azure/devops/pipelines/process/scheduled-triggers?view=azure-devops), [agentless delay](https://learn.microsoft.com/en-us/azure/devops/pipelines/tasks/reference/delay-v1?view=azure-pipelines) and [AKS start and stop](https://learn.microsoft.com/en-us/azure/aks/start-stop-cluster).
