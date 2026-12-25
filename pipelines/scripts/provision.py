"""Privileged entry point. Run only on a fresh protected Azure Pipelines agent."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from uuid import UUID

from preflight import az, check_identity, config, group_exists, require, run as preflight

ROOT = Path(__file__).resolve().parents[2]
BOOT = ROOT / "terraform/bootstrap"
DEV = ROOT / "terraform/environments/dev"
TTL_SECONDS = 3600


def tf(root, *args, capture=False, allowed=(0,)):
    result = subprocess.run(["terraform", "-chdir=" + str(root), *args],
                            stdout=subprocess.PIPE if capture else None, text=True)
    require(result.returncode in allowed, f"Terraform {args[0]} failed ({result.returncode})")
    return result.stdout if capture else result.returncode


def init(root, *options):
    tf(root, "init", "-lockfile=readonly", *options)


def backend(target):
    subprocess.run(["pwsh", "-NoProfile", "-File", str(ROOT / "terraform/Write-BackendConfig.ps1"),
                    "-Target", target], check=True)


def storage(state, container, verb, key, *opts):
    return az("storage", "blob", verb, "--account-name", state["account"],
              "--container-name", container, "--name", key, "--auth-mode", "login", *opts)


def exists(state, container, key):
    return storage(state, container, "exists", key)["exists"]


def inspect(root, path, destroy=False):
    data = json.loads(tf(root, "show", "-json", str(path), capture=True))
    check_changes(data, destroy)
    return data


def check_changes(data, destroy):
    require(not data.get("errored") and data.get("complete") is True, "Incomplete plan")
    for item in data.get("resource_changes", []):
        actions = item["change"]["actions"]
        if destroy:
            require(actions in (["delete"], ["no-op"], ["read"]), "Unexpected destroy action")
        else:
            require(not set(actions).intersection({"delete", "forget"}),
                    "Destructive change blocked for " + item["address"])


def saved_plan(root, path, destroy=False):
    flags = ["-destroy"] if destroy else []
    tf(root, "plan", "-lock-timeout=2m", "-out=" + str(path), *flags)
    return inspect(root, path, destroy)


def bootstrap(env, path, *, apply=False):
    state = env["state"]
    group = state["resource_group"]
    present = group_exists(group, env["region"])
    require(az("provider", "show", "-n", "Microsoft.Storage")["registrationState"] == "Registered",
            "Register Microsoft.Storage")
    container, key = state["bootstrap_container"], state["bootstrap_key"]
    if present:
        accounts = az("storage", "account", "list", "-g", group)
        require(any(a["name"] == state["account"] for a in accounts),
                "Existing backend group without expected storage. Review ownership and recover state.")
        require(exists(state, container, key), "Missing bootstrap state. Follow recovery runbook.")
        backend("bootstrap")
        init(BOOT)
    else:
        require(az("storage", "account", "check-name", "-n", state["account"])["nameAvailable"],
                "Unexpected storage account or name collision")
        init(BOOT)
    if not present or not apply:
        saved_plan(BOOT, path)
    if not apply:
        return
    if not present:
        tf(BOOT, "apply", str(path))
        require(not exists(state, container, key), "Destination already exists. Recover manually.")
        backend("bootstrap")
        init(BOOT, "-migrate-state", "-force-copy")
    require(exists(state, container, key), "Remote bootstrap state missing")
    addresses = set(tf(BOOT, "state", "list", capture=True).splitlines())
    require({"azurerm_resource_group.state", "azurerm_storage_account.state",
             "azurerm_storage_container.state", "azurerm_storage_container.bootstrap"} <= addresses,
            "Incomplete backend state. Recover before retrying.")
    if "azurerm_storage_container.sessions" not in addresses:
        # Upgrade an existing protected backend only for this additive change.
        data = saved_plan(BOOT, path)
        changes = [(item["address"], item["change"]["actions"])
                   for item in data["resource_changes"] if item["change"]["actions"] != ["no-op"]]
        require(changes == [("azurerm_storage_container.sessions", ["create"])],
                "Unexpected backend changes. Review separately.")
        tf(BOOT, "apply", str(path))
    tf(BOOT, "plan", "-lock-timeout=2m", "-detailed-exitcode")


def check_backend_inventory(env, folder):
    state = env["state"]
    group, account = state["resource_group"], state["account"]
    require(not group_exists(env["platform"]["resource_group"], env["region"]),
            "Remove dev infrastructure before decommissioning the backend")
    resources = az("resource", "list", "-g", group)
    require(len(resources) == 1 and resources[0]["name"] == account and
            resources[0]["type"].lower() == "microsoft.storage/storageaccounts",
            "Expected only the configured storage account in the backend group")
    auth = ("--account-name", account, "--auth-mode", "login", "--num-results", "*")
    containers = {item["name"] for item in az("storage", "container", "list", *auth)}
    allowed = {state["bootstrap_container"]: state["bootstrap_key"],
               state["container"]: state["key"], state["session_container"]: "current-session"}
    require(containers == set(allowed), "Unexpected backend container inventory")
    for container, key in allowed.items():
        blobs = az("storage", "blob", "list", *auth, "--container-name", container)
        for blob in blobs:
            require(blob["name"] == key and blob["properties"]["lease"]["status"] == "unlocked",
                    "Unexpected or leased blob. Stop other runs and check the backup inventory.")
        if container == state["container"] and blobs:
            path = folder / "dev.tfstate"
            path.unlink(missing_ok=True)
            storage(state, container, "download", key, "--file", str(path))
            require(json.loads(path.read_text())["resources"] == [], "Dev state still tracks resources")


def check_backend_deletes(env, data):
    state = env["state"]
    group = f"/subscriptions/{env['azure']['subscription_id']}/resourceGroups/{state['resource_group']}"
    account = f"{group}/providers/Microsoft.Storage/storageAccounts/{state['account']}"
    expected = {"azurerm_resource_group.state": group,
                "azurerm_storage_account.state": account,
                "azurerm_storage_management_policy.plans": account + "/managementPolicies/default"}
    for label, key in (("bootstrap", "bootstrap_container"), ("state", "container"),
                       ("sessions", "session_container")):
        expected["azurerm_storage_container." + label] = account + "/blobServices/default/containers/" + state[key]
    changes = data["resource_changes"]
    require({item["address"] for item in changes} == set(expected), "Unexpected backend plan inventory")
    for item in changes:
        change = item["change"]
        require(change["actions"] == ["delete"] and
                change["before"]["id"].casefold() == expected[item["address"]].casefold(),
                "Unexpected backend target " + item["address"])


def decommission(env, path):
    state = env["state"]
    require(exists(state, state["bootstrap_container"], state["bootstrap_key"]),
            "Missing bootstrap state. Stop and investigate.")
    backend("bootstrap")
    init(BOOT)
    # The backend cannot store its own final deletion. Use a provider-only local
    # root on the private agent, leaving the normal root's prevent_destroy intact.
    with tempfile.TemporaryDirectory(dir=path.parent) as temp:
        folder = Path(temp)
        check_backend_inventory(env, folder)
        for name in ("versions.tf", "variables.tf", ".terraform.lock.hcl"):
            shutil.copyfile(BOOT / name, folder / name)
        init(folder)
        snapshot = tf(BOOT, "state", "pull", capture=True)
        (folder / "terraform.tfstate").write_text(snapshot)
        check_backend_deletes(env, saved_plan(folder, path, destroy=True))
        check_backend_inventory(env, folder)
        require(tf(BOOT, "state", "pull", capture=True) == snapshot, "Bootstrap state changed. Replan.")
        tf(folder, "apply", "-lock-timeout=2m", str(path))
    require(not group_exists(state["resource_group"], env["region"]), "Backend group still exists")


def fingerprint(path, action, created, job, context):
    fields = ("BUILD_SOURCEVERSION", "BUILD_BUILDID", "TF_VAR_subscription_id",
              "TF_VAR_tenant_id", "AKS_VERSION")
    meta = [action, created, job, *(context[k] for k in fields)]
    return hashlib.sha256(json.dumps(meta).encode() + path.read_bytes()).hexdigest()


def verify_review(path, action, context, now):
    created = int(context["REVIEW_TIME"])
    require(0 <= now - created <= TTL_SECONDS, "Expired plan. Start a new run.")
    require(fingerprint(path, action, created, context["REVIEW_JOB"], context)
            == context["REVIEW_HASH"], "Plan content or review context changed")


def inventory(env):
    group = env["platform"]["resource_group"]
    print("Affected tenant catalog:", ", ".join(env["namespaces"]))
    for resource in az("resource", "list", "-g", group):
        print(resource["type"], resource["name"])


def execute(env, path, action, phase):
    state = env["state"]
    destroy = action in ("destroy", "destroy-all")
    group = env["platform"]["resource_group"]
    require(group.casefold() != state["resource_group"].casefold(), "State and dev groups must differ")
    present = group_exists(group, env["region"])
    require(present or (not destroy and phase != "verify"), "Expected dev group is missing")
    if destroy:
        inventory(env)
    else:
        clusters = az("aks", "list", "-g", group) if present else []
        require(all(c["powerState"]["code"] == "Running" for c in clusters),
                "Start AKS manually before planning or applying updates")
        existing = 0
        if clusters:
            require(len(clusters) == 1 and clusters[0]["name"] == env["platform"]["cluster"],
                    "Unexpected existing AKS inventory")
            pools = clusters[0]["agentPoolProfiles"]
            if len(pools) == 1 and pools[0]["vmSize"] == env["capacity"]["vm_size"]:
                existing = min(pools[0]["count"], env["capacity"]["nodes"])
        preflight(existing)
    backend("dev")
    require(not state["key"].startswith("plans/"), "Reserved plan prefix")
    require(not present or exists(state, state["container"], state["key"]),
            "Existing dev group without state. Review ownership and recover before retrying.")
    init(DEV, "-backend-config=dev.tfbackend")
    addresses = tf(DEV, "state", "list", capture=True).splitlines() if present else []
    if present:
        require("module.platform.azurerm_resource_group.dev" in addresses,
                "Dev group is not managed by this state. Review ownership before importing.")
    if destroy:
        expected = f"/subscriptions/{env['azure']['subscription_id']}/resourceGroups/{group}"
        snapshot = json.loads(tf(DEV, "state", "pull", capture=True))
        managed = [instance["attributes"]["id"] for resource in snapshot["resources"]
                   if resource["mode"] == "managed" for instance in resource["instances"]]
        require(managed and all(rid.casefold() == expected.casefold() or
                                rid.casefold().startswith(expected.casefold() + "/") for rid in managed),
                "Dev state references resources outside the configured sandbox group")
    if phase == "verify":
        verify_platform(env)
        return
    context = os.environ
    job = str(UUID(context["SYSTEM_JOBID"] if phase == "plan" else context["REVIEW_JOB"]))
    blob = f"plans/{context['BUILD_BUILDID']}/{job}.tfplan"
    if phase == "plan":
        created = int(time.time())
        data = saved_plan(DEV, path, destroy)
        if action == "plan":
            return
        require(data.get("applyable"), "No executable changes. Use verify for an existing platform.")
        digest = fingerprint(path, action, created, job, context)
        storage(state, state["container"], "upload", blob, "--file", str(path), "--overwrite", "false")
        for key, value in (("hash", digest), ("created", created), ("job", job)):
            print(f"##vso[task.setvariable variable={key};isOutput=true;isReadOnly=true]{value}")
        print("Review SHA-256:", digest)
        return

    require(phase == "execute" and action in ("apply", "destroy", "destroy-all"), "Invalid execution mode")
    storage(state, state["container"], "download", blob, "--file", str(path))
    try:
        verify_review(path, action, context, time.time())
        reviewed = inspect(DEV, path, destroy)
        fresh = saved_plan(DEV, path.with_suffix(".check"), destroy)
        for field in ("resource_changes", "output_changes", "resource_drift", "variables"):
            require(reviewed.get(field) == fresh.get(field), "Plan changed since planning. Replan.")
        verify_review(path, action, context, time.time())
        # Terraform also verifies the remote lineage and serial under its native lease.
        tf(DEV, "apply", "-lock-timeout=2m", str(path))
    finally:
        storage(state, state["container"], "delete", blob)
    if destroy:
        require(not tf(DEV, "state", "list", capture=True).strip(), "Dev state still contains resources")
        require(not group_exists(group, env["region"]), "Dev group still exists. Keeping backend.")
        if action == "destroy-all":
            print("Dev removed. Decommissioning the sandbox backend and both Terraform states.")
            decommission(env, path.with_suffix(".check"))
    else:
        verify_platform(env)


def verify_platform(env):
    names = env["platform"]
    group = names["resource_group"]
    clusters = az("aks", "list", "-g", group)
    registries = az("acr", "list", "-g", group)
    require([c["name"] for c in clusters] == [names["cluster"]] and
            [r["name"] for r in registries] == [names["registry"]], "Unexpected AKS or ACR inventory")
    cluster = clusters[0]
    require(cluster["powerState"]["code"] == "Running" and cluster["provisioningState"] == "Succeeded",
            "AKS is not running successfully")
    pools = cluster["agentPoolProfiles"]
    size = env["capacity"]
    require(len(pools) == 1 and pools[0]["vmSize"] == size["vm_size"]
            and pools[0]["count"] == size["nodes"] and pools[0]["osDiskType"] == size["disk_type"]
            and pools[0]["osDiskSizeGb"] == size["disk_gb"], "Unexpected node pool configuration")
    registry = az("acr", "show", "-g", group, "-n", names["registry"])
    require(registry.get("roleAssignmentMode") == "LegacyRegistryPermissions"
            and not registry["adminUserEnabled"], "Check ACR permission mode")
    grants = az("role", "assignment", "list", "--scope", registry["id"], "--fill-principal-name", "false")
    principal = cluster["identityProfile"]["kubeletidentity"]["objectId"]
    require(any(g["principalId"] == principal and g["roleDefinitionName"] == "AcrPull"
                for g in grants), "Kubelet AcrPull missing")
    tf(DEV, "plan", "-detailed-exitcode", "-lock-timeout=2m")
    contracts = json.loads(tf(DEV, "output", "-json", "deployment_contract", capture=True))
    folder = Path(os.environ["AGENT_TEMPDIRECTORY"]) / "contracts"
    folder.mkdir()
    require(set(contracts) == set(env["namespaces"]), "Unexpected contract inventory")
    for ns, contract in contracts.items():
        require(re.fullmatch("[a-z0-9-]+", ns) and contract == {
            "cluster_name": names["cluster"], "resource_group": group,
            "registry_login_server": registry["loginServer"], "namespace": ns, "region": env["region"]
        }, "Unexpected deployment contract")
        (folder / (ns + ".json")).write_text(json.dumps(contract, indent=2))


def main(phase, action):
    require(os.environ["BUILD_SOURCEBRANCH"] == "refs/heads/main" and
            os.environ["BUILD_REASON"] == "Manual", "Manual protected main runs only")
    env = config()
    target = check_identity(az("account", "show"), env)
    os.environ.update(ARM_SUBSCRIPTION_ID=target["subscription_id"],
                      TF_VAR_subscription_id=target["subscription_id"],
                      TF_VAR_tenant_id=target["tenant_id"])
    path = Path(os.environ["AGENT_TEMPDIRECTORY"]) / "review.tfplan"
    try:
        if phase == "bootstrap" and action == "destroy":
            decommission(env, path)
        elif phase == "bootstrap":
            bootstrap(env, path, apply=action == "apply")
        else:
            execute(env, path, action, phase)
    finally:
        path.unlink(missing_ok=True)
        path.with_suffix(".check").unlink(missing_ok=True)


if __name__ == "__main__":
    main(*sys.argv[1:])
