"""AKS lifecycle entry point. Mutations run only inside the protected dev stage."""
import os
import subprocess
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from preflight import az, check_identity, config, group_exists, require

SLOTS = {"Amsterdam-18UTC": 18, "Amsterdam-19UTC": 19}
AMSTERDAM = ZoneInfo("Europe/Amsterdam")


def operation(reason, requested, slot, now):
    if reason == "Manual":
        require(requested in {"start", "stop", "status", "expire"}, "Unknown action")
        return requested
    require(reason == "Schedule" and slot in SLOTS, "Unexpected trigger or schedule")
    # Use the scheduled instant, since a release may hold the lock past the hour.
    utc = now.astimezone(timezone.utc)
    scheduled = utc.replace(hour=SLOTS[slot], minute=0, second=0, microsecond=0)
    if scheduled > utc:
        scheduled -= timedelta(days=1)
    require(utc - scheduled < timedelta(hours=12), "Stale shutdown. Check power manually.")
    return "stop" if scheduled.astimezone(AMSTERDAM).hour == 20 else "skip"


def session(env, action, cluster, run_id):
    """Only starts and expiry need the isolated marker, never a normal stop."""
    if action not in ("start", "expire"):
        return True
    state = env["state"]
    container = state["session_container"]
    require(container not in (state["container"], state["bootstrap_container"]),
            "Session container must be isolated from state")
    args = ("--account-name", state["account"], "--container-name", container,
            "--name", "current-session", "--auth-mode", "login")
    principal = cluster["identity"]["userAssignedIdentities"]
    identities = [v["principalId"] for v in principal.values()]
    require(len(identities) == 1 and identities[0] and run_id.isdecimal(),
            "Cannot identify platform generation or pipeline run")
    marker = f"{identities[0]}-{run_id}"
    if action == "start":
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "session"
            path.write_text(marker, encoding="ascii")
            az("storage", "blob", "upload", *args, "--file", str(path),
               "--metadata", "session=" + marker, "--overwrite", "true")
    current = az("storage", "blob", "show", *args)["metadata"]["session"]
    if action == "start":
        require(current == marker, "Could not verify session marker")
    return current == marker


def reconcile(env, action, run_id, polls=60):
    require(action in {"status", "start", "stop", "expire"}, "Invalid power action")
    names = env["platform"]
    args = ("-g", names["resource_group"], "-n", names["cluster"])
    target = "Running" if action == "start" else "Stopped"
    issued = False
    checked_session = False
    for attempt in range(polls):
        if attempt:
            time.sleep(20)
        cluster = az("aks", "show", *args)
        require(cluster["location"] == env["region"] and cluster["name"] == names["cluster"],
                "Unexpected AKS target")
        power = cluster["powerState"]["code"]
        state = cluster["provisioningState"]
        print(f"{names['cluster']} power={power} provisioning={state}", flush=True)
        if action == "status":
            return
        require(state not in ("Failed", "Canceled"), "AKS provisioning needs operator attention")
        if state != "Succeeded":
            continue
        require(power in ("Running", "Stopped"), "Unknown AKS power state")
        if not checked_session:
            if not session(env, action, cluster, run_id):
                print("Session superseded. No shutdown requested.")
                return
            checked_session = True
        if power == target:
            print(f"Confirmed Azure power state {target}.")
            return
        if not issued:
            command = "start" if action == "start" else "stop"
            az("aks", command, *args, "--no-wait")
            issued = True
    raise TimeoutError(f"Azure did not confirm {target}. Check cluster operations before retrying.")


def main():
    require(os.environ["BUILD_SOURCEBRANCH"] == "refs/heads/main", "Protected main only")
    action = operation(os.environ["BUILD_REASON"], os.environ["REQUESTED_ACTION"],
                       os.environ.get("CRON_SLOT"), datetime.now(timezone.utc))
    if action == "skip":
        print("Inactive UTC slot for Europe/Amsterdam. No power change.")
        return
    print("Stopping affects every tenant. ACR, IPv4, networking and blob storage can still incur "
          "charges. See the latest cost-report stopped column.")
    env = config()
    check_identity(az("account", "show"), env)
    if action in ("stop", "expire") and not group_exists(env["platform"]["resource_group"], env["region"]):
        print("Sandbox group is absent. Nothing to stop.")
        return
    reconcile(env, action, os.environ["BUILD_BUILDID"])
    if action != "start":
        print("##vso[task.setvariable variable=reportResidual]yes")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TimeoutError, subprocess.CalledProcessError):
        print("##vso[task.logissue type=warning]Lifecycle operation unconfirmed. Check the final job result.")
        raise
