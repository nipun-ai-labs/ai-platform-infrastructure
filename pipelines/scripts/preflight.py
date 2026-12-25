"""Read-only checks for dev. No Azure credentials are loaded during unit tests."""
import ipaddress
import itertools
import json
import os
import re
import subprocess
from pathlib import Path
from uuid import UUID


def config():
    root = Path(__file__).resolve().parents[2] / "terraform/environments"
    result = subprocess.run(
        ["terraform", "console", "-no-color"], cwd=root,
        input='jsonencode(yamldecode(file("dev/variables.yml")))\n',
        text=True, check=True, capture_output=True)
    return json.loads(json.loads(result.stdout))


def require(ok, message):
    if not ok:
        raise ValueError(message)


def validate_network(env):
    net = env["network"]
    capacity = env["capacity"]
    require(env["region"] == "westeurope" and capacity == dict(
        vm_size="Standard_D4ds_v4", nodes=2, surge=1, disk_type="Ephemeral", disk_gb=128),
        "Review region, sizing and price assumptions before changing the baseline")
    nodes = capacity["nodes"] + capacity["surge"]
    vnet, subnet, services, pods = (
        ipaddress.IPv4Network(net[key]) for key in ("vnet", "subnet", "services", "pods"))
    dns = ipaddress.IPv4Address(net["dns"])
    require(subnet.subnet_of(vnet) and subnet.num_addresses - 5 >= nodes,
            "Node subnet must fit inside VNet with space for Azure reservations and surge")
    require(pods.num_addresses >= nodes * 256, "Overlay needs a /24 per node including surge")
    require(services.network_address + 1 < dns < services.broadcast_address,
            "DNS must be a usable service IP after the Kubernetes service")
    ranges = [vnet, services, pods]
    for a, b in itertools.combinations(ranges, 2):
        require(not a.overlaps(b), f"{a} overlaps {b}")
    for other in net["connected_ranges"]:
        require(not any(a.overlaps(ipaddress.IPv4Network(other)) for a in ranges),
                f"Overlap with connected network {other}")


def az(*args):
    result = subprocess.check_output(
        ["az", *args, "--only-show-errors", "-o", "json"], text=True)
    return json.loads(result) if result.strip() else None


def check_capacity(env, skus, usage, existing_nodes=0):
    size = env["capacity"]
    sku = next((s for s in skus if s["name"] == size["vm_size"]), None)
    require(sku and not any(r["type"] == "Location" for r in sku["restrictions"]),
            "Requested SKU unavailable or restricted")
    caps = {c["name"]: c["value"] for c in sku["capabilities"]}
    require(str(caps.get("EphemeralOSDiskSupported")).lower() == "true",
            "SKU does not confirm ephemeral OS disk support")
    require(int(caps.get("MaxResourceVolumeMB", 0)) >= size["disk_gb"] * 1024,
            "Insufficient temporary storage for ephemeral OS disk")
    cores = int(caps["vCPUs"])
    required = cores * (size["nodes"] + size["surge"] - existing_nodes)
    require(cores == 4 and sku["family"].lower() == "standardddsv4family",
            "Unexpected VM family or core count")
    for name in ("cores", sku["family"]):
        quota = next((q for q in usage if q["name"]["value"].lower() == name.lower()), None)
        require(quota and quota["limit"] - quota["currentValue"] >= required,
                f"Missing quota or fewer than {required} free vCPUs for {name}")
        print(f"{name}: {quota['limit'] - quota['currentValue']} free, {required} required")


def expected_identity():
    targets = {}
    errors = []
    for field, key, variable in (("id", "EXPECTED_SUBSCRIPTION", "expectedSubscriptionId"),
                                 ("tenantId", "EXPECTED_TENANT", "expectedTenantId")):
        raw = os.environ.get(key, "")
        if not raw.strip() or raw.startswith("$("):
            errors.append(f"{variable} is missing or unresolved")
        elif not re.fullmatch(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}", raw) or not UUID(raw).int:
            errors.append(f"{variable} must be a nonzero GUID without quotes or spaces")
        else:
            targets[field] = UUID(raw)
    if errors:
        raise ValueError(". ".join(errors) + ". Set both values in this Azure DevOps pipeline's Variables.")
    return targets


def check_identity(account):
    for field, expected in expected_identity().items():
        require(UUID(account[field]) == expected, f"Unexpected Azure {field}")
    require(account["state"] == "Enabled", "Subscription disabled")


def group_exists(name, region):
    present = az("group", "exists", "-n", name)
    require(isinstance(present, bool), "Could not determine resource group existence")
    if present:
        require(az("group", "show", "-n", name)["location"] == region,
                f"Unexpected location for resource group {name}")
    return present


def run(existing_nodes=0):
    env = config()
    validate_network(env)
    check_identity(az("account", "show"))
    region = env["region"]
    names = env["platform"]
    for provider in ("Storage", "Compute", "Network", "ManagedIdentity",
                     "ContainerRegistry", "ContainerService"):
        status = az("provider", "show", "-n", "Microsoft." + provider)
        require(status["registrationState"] == "Registered", f"Register Microsoft.{provider}")
    state_present = group_exists(env["state"]["resource_group"], region)
    dev_present = group_exists(names["resource_group"], region)
    check_capacity(env, az("vm", "list-skus", "-l", region, "--size", env["capacity"]["vm_size"],
                           "--resource-type", "virtualMachines", "--all"),
                   az("vm", "list-usage", "-l", region), existing_nodes)
    patch = os.environ["AKS_VERSION"]
    require(re.fullmatch(r"1\.\d+\.\d+", patch), "Set AKS_VERSION to an exact patch")
    versions = az("aks", "get-versions", "-l", region)["values"]
    require(any(not v.get("isPreview") and patch in v["patchVersions"] for v in versions),
            "Requested AKS patch unavailable")
    registry = names["registry"]
    require(re.fullmatch("[a-z0-9]{5,50}", registry), "Invalid registry name")
    existing = az("acr", "list", "-g", names["resource_group"]) if dev_present else []
    if any(r["name"] == registry for r in existing):
        item = az("acr", "show", "-g", names["resource_group"], "-n", registry)
        require(item["location"] == region and item["sku"]["name"] == "Basic"
                and not item["adminUserEnabled"]
                and item.get("roleAssignmentMode") == "LegacyRegistryPermissions",
                "Existing registry incompatible or role assignment mode unverified")
    else:
        require(az("acr", "check-name", "-n", registry)["nameAvailable"],
                "Registry name unavailable")
    state = env["state"]
    accounts = az("storage", "account", "list", "-g", state["resource_group"]) if state_present else []
    if not any(a["name"] == state["account"] for a in accounts):
        require(az("storage", "account", "check-name", "-n", state["account"])["nameAvailable"],
                "Storage name unavailable")
        print("Backend pending bootstrap. No state access tested.")
    else:
        print("Storage exists. Verify container access as the infrastructure identity before plan.")
    print("Read-only Azure preflight passed.")


if __name__ == "__main__":
    run()
