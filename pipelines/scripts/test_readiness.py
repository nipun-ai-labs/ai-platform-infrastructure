import os
import unittest
from unittest.mock import patch

import cost
import preflight


def node_capabilities():
    return [dict(name="vCPUs", value="4"),
            dict(name="EphemeralOSDiskSupported", value="True"),
            dict(name="MaxResourceVolumeMB", value="153600")]


class Readiness(unittest.TestCase):
    def setUp(self):
        self.env = preflight.config()

    def test_address_space(self):
        preflight.validate_network(self.env)
        for key, bad in (("subnet", "10.40.0.0/30"), ("services", "10.40.0.0/16"),
                         ("pods", "10.42.0.0/23"), ("dns", "10.41.0.1"),
                         ("connected_ranges", ["10.40.4.0/24"])):
            with self.subTest(key=key), self.assertRaises(ValueError):
                preflight.validate_network(dict(self.env, network=dict(self.env["network"], **{key: bad})))

    def test_capacity(self):
        family = "standardDDSv4Family"
        skus = [dict(name="Standard_D4ds_v4", family=family, restrictions=[],
                     capabilities=node_capabilities())]
        usage = [dict(name=dict(value=k), limit=16, currentValue=4) for k in ("cores", family)]
        preflight.check_capacity(self.env, skus, usage)
        for q in usage:
            q["currentValue"] = 5
            with self.assertRaises(ValueError):
                preflight.check_capacity(self.env, skus, usage)
            q["currentValue"] = 4
        for capability, bad in (("EphemeralOSDiskSupported", "False"),
                                ("MaxResourceVolumeMB", "65536")):
            caps = node_capabilities()
            next(c for c in caps if c["name"] == capability)["value"] = bad
            with self.subTest(capability=capability), self.assertRaisesRegex(ValueError, "ephemeral"):
                preflight.check_capacity(self.env, [dict(skus[0], capabilities=caps)], usage)
        skus[0]["restrictions"] = [{"type": "Location"}]
        with self.assertRaises(ValueError):
            preflight.check_capacity(self.env, skus, usage)

    def test_unresolved_pipeline_variables(self):
        with patch.dict(os.environ, {"EXPECTED_SUBSCRIPTION": "$(expectedSubscriptionId)"}, clear=True):
            with self.assertRaisesRegex(ValueError, "expectedSubscriptionId.*expectedTenantId"):
                preflight.expected_identity()

    def test_malformed_tenant_does_not_echo_input(self):
        with patch.dict(os.environ, EXPECTED_TENANT="invalid-private-value",
                        EXPECTED_SUBSCRIPTION="00000000-0000-0000-0000-000000000001"):
            with self.assertRaisesRegex(ValueError, "expectedTenantId") as result:
                preflight.expected_identity()
            self.assertNotIn("invalid-private-value", str(result.exception))

    def test_wrong_subscription(self):
        tenant, sub = ("00000000-0000-0000-0000-00000000000" + n for n in "12")
        with patch.dict(os.environ, EXPECTED_TENANT=tenant, EXPECTED_SUBSCRIPTION=sub):
            with self.assertRaises(ValueError):
                preflight.check_identity(dict(tenantId=tenant, id=tenant, state="Enabled"))

    def test_price_selection(self):
        row = dict(currencyCode="EUR", type="Consumption", unitOfMeasure="1 Hour",
                   tierMinimumUnits=0, productName="Linux", meterName="D4ds v4",
                   meterId="test", retailPrice=1)
        def synthetic(region, service, predicate):
            return [row, dict(row, productName="Windows")] if service == "Virtual Machines" else []
        self.env["cost"]["pipeline_monthly_eur"] = 0
        body, review = cost.report(self.env, synthetic)
        self.assertIn("**Priced subtotal** | 0.00 | 40.00 | 1460.00", body)
        self.assertTrue(review)
        with self.assertRaises(ValueError):
            cost.select([row, row], "D4ds v4", "1 Hour")

    def test_unavailable_prices_require_review(self):
        def offline(*args):
            raise TimeoutError()
        body, review = cost.report(self.env, offline)
        self.assertTrue(review)
        self.assertIn("Linux nodes (TimeoutError)", body)

    def test_preflight_before_bootstrap(self):
        tenant, sub = ("00000000-0000-0000-0000-00000000000" + n for n in "12")
        family = "standardDDSv4Family"
        responses = {
            ("account", "show"): dict(tenantId=tenant, id=sub, state="Enabled"),
            ("provider", "show"): dict(registrationState="Registered"),
            ("group", "exists"): False,
            ("vm", "list-skus"): [dict(name="Standard_D4ds_v4", family=family,
                                     restrictions=[], capabilities=node_capabilities())],
            ("vm", "list-usage"): [dict(name=dict(value=k), limit=12, currentValue=0)
                                   for k in ("cores", family)],
            ("aks", "get-versions"): dict(values=[dict(patchVersions={"1.34.0": {}})]),
            ("acr", "check-name"): dict(nameAvailable=True),
            ("storage", "account", "check-name"): dict(nameAvailable=True),
        }

        def fake(*args):
            return responses[args[:3] if args[0] == "storage" else args[:2]]

        with patch.dict(os.environ, EXPECTED_TENANT=tenant, EXPECTED_SUBSCRIPTION=sub,
                        AKS_VERSION="1.34.0"), patch.object(preflight, "az", fake):
            preflight.run()
            responses[("acr", "check-name")]["nameAvailable"] = False
            with self.assertRaisesRegex(ValueError, "Registry name unavailable"):
                preflight.run()
