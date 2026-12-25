"""Report non-binding retail estimates. Never turn unknown costs into zero."""
import json
import math
import os
import re
import time
from urllib.error import HTTPError
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from urllib.request import urlopen

from preflight import config, validate_network

HOURS = 730
SCENARIOS = (0, 20, HOURS)
# Service, additional OData predicate, full meter name, unit, quantity.
METERS = {
    "Linux nodes": ("Virtual Machines", "armSkuName eq '{vm_size}'",
                    r"D4ds v4", "1 Hour", lambda e, h: e["capacity"]["nodes"] * h),
    "ACR Basic": ("Container Registry", "skuName eq 'Basic'",
                  r"Basic (Registry Unit|Registry)", "1/Day", lambda e, h: HOURS / 24),
    "Standard load balancer": ("Load Balancer", "skuName eq 'Standard'",
                  r"Standard Included LB Rules and Outbound Rules", "1 Hour", lambda e, h: HOURS),
    "Standard IPv4": ("Virtual Network", "productName eq 'IP Addresses'",
                  r"Standard IPv4 Static Public IP", "1 Hour", lambda e, h: HOURS),
    "State storage": ("Storage", "skuName eq 'Hot LRS' and productName eq 'General Block Blob v2'",
                  r"Hot LRS Data Stored", "1 GB/Month", lambda e, h: e["cost"]["state_gb"]),
}


def prices(region, service, predicate):
    query = (f"armRegionName eq '{region}' and serviceName eq '{service}' "
             f"and priceType eq 'Consumption' and {predicate}")
    url = "https://prices.azure.com/api/retail/prices?" + urlencode({
        "currencyCode": "'EUR'", "$filter": query, "api-version": "2023-01-01-preview"})
    for _ in range(10):
        if not url:
            return
        if urlsplit(url).netloc != "prices.azure.com" or urlsplit(url).scheme != "https":
            raise ValueError("Unexpected pagination URL")
        for attempt in range(3):
            try:
                with urlopen(url, timeout=15) as response:
                    page = json.load(response)
                break
            except OSError as exc:
                if attempt == 2 or (isinstance(exc, HTTPError) and exc.code < 500 and exc.code != 429):
                    raise
                time.sleep(2 ** attempt)
        yield from page["Items"]
        url = page.get("NextPageLink")
    if url:
        raise ValueError("Too many price pages")


def select(rows, meter, unit):
    matches = [r for r in rows if r["currencyCode"] == "EUR" and r["type"] == "Consumption"
               and r["unitOfMeasure"] == unit and r["tierMinimumUnits"] == 0
               and re.fullmatch(meter, r["meterName"], re.I)
               and not re.search("windows|spot|low priority|promo", r["productName"], re.I)
               and r["retailPrice"] > 0 and math.isfinite(r["retailPrice"])]
    if len(matches) != 1:
        raise ValueError(f"{len(matches)} eligible meters")
    return matches[0]


def report(env, fetch=prices):
    validate_network(env)
    totals = [0.0] * len(SCENARIOS)
    missing = ["Bandwidth and processed data", "Blob operations and retained versions"]
    lines = ["# Dev monthly retail estimate (EUR)", "",
             f"{datetime.now(timezone.utc).isoformat()} | {env['region']} | "
             f"Commit {os.environ.get('BUILD_SOURCEVERSION', 'local')}", "",
             "| Component and price | Stopped | 20 hours | 730 hours |",
             "|---|---:|---:|---:|"]

    priced = []
    def add(label, amounts):
        for i, amount in enumerate(amounts):
            totals[i] += amount
        priced.append(f"| {label} | " + " | ".join(f"{n:.2f}" for n in amounts) + " |")

    for label, (service, predicate, meter, unit, quantity) in METERS.items():
        try:
            region = "Global" if service == "Load Balancer" else env["region"]
            if label == "State storage":
                region = env["state"]["storage_region"]
            predicate = predicate.format(vm_size=env["capacity"]["vm_size"])
            row = select(fetch(region, service, predicate), meter, unit)
            rate = row["retailPrice"]
            add(f"{label} ({region}, {rate} per {unit}, {row['meterId']})",
                [rate * quantity(env, h) for h in SCENARIOS])
        except (OSError, ValueError, KeyError, TypeError) as error:
            missing.append(f"{label} ({type(error).__name__})")
    paid = env["cost"]["pipeline_monthly_eur"]
    if paid is None:
        missing.append("Azure DevOps capacity")
    elif type(paid) in (float, int) and math.isfinite(paid) and paid >= 0:
        add("Azure DevOps", [paid] * len(SCENARIOS))
    else:
        raise ValueError("Expected a nonnegative monthly pipeline cost")
    if priced:
        lines.extend(priced)
        lines.append("| **Priced subtotal** | " + " | ".join(f"{n:.2f}" for n in totals) + " |")
    else:
        lines.append("| **No prices available** | — | — | — |")
    limit = env["cost"]["threshold_eur"]
    review = bool(missing) or totals[1] > limit
    lines.extend(["", "Unpriced items", ""] + ["- " + item for item in missing])
    lines.extend(["", f"20-hour threshold €{limit}. Cost warning: {review}.",
                  "Ephemeral OS disks have no separate charge. Networking and registry are modeled for the full month. "
                  "Usage, taxes and negotiated discounts may change actual charges."])
    return "\n".join(lines), review


if __name__ == "__main__":
    body, review = report(config())
    path = Path(os.environ["AGENT_TEMPDIRECTORY"]) / "cost.md"
    path.write_text(body, encoding="utf-8")
    print(f"##vso[task.uploadsummary]{path}")
    if review:
        print("##vso[task.logissue type=warning]Estimate incomplete or above the 20-hour budget. Dev execution continues.")
