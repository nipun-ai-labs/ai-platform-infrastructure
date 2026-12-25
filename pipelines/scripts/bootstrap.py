"""Privileged entry point. Run only on a fresh protected Azure Pipelines agent."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from preflight import az, check_identity, config, group_exists, require

ROOT = Path(__file__).resolve().parents[2]
BOOT = ROOT / "terraform/bootstrap"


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


def main(action):
    require(os.environ["BUILD_SOURCEBRANCH"] == "refs/heads/main" and
            os.environ["BUILD_REASON"] == "Manual", "Manual protected main runs only")
    env = config()
    require(action in ("plan", "apply", "destroy"), "Unknown Terraform action")
    target = check_identity(az("account", "show"), env)
    os.environ.update(ARM_SUBSCRIPTION_ID=target["subscription_id"],
                      TF_VAR_subscription_id=target["subscription_id"],
                      TF_VAR_tenant_id=target["tenant_id"])
    with tempfile.TemporaryDirectory(dir=os.environ["AGENT_TEMPDIRECTORY"]) as temp:
        path = Path(temp) / "backend.tfplan"
        if action == "destroy":
            decommission(env, path)
        else:
            bootstrap(env, path, apply=action == "apply")


if __name__ == "__main__":
    main(*sys.argv[1:])
