import json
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

    def test_dev_state_scope(self):
        group = self.env["platform"]["resource_group"]
        expected = f"/subscriptions/{self.env['azure']['subscription_id']}/resourceGroups/{group}"
        with patch.object(preflight.subprocess, "check_output") as pull:
            pull.return_value = ""
            preflight.check_dev_state(self.env, False)
            with self.assertRaisesRegex(ValueError, "without matching state"):
                preflight.check_dev_state(self.env, True)
            ids = [expected, expected + "/providers/example"]
            for outside in (False, True):
                if outside:
                    ids.append(expected + "-other")
                pull.return_value = json.dumps({"resources": [{"mode": "managed", "instances": [
                    {"attributes": {"id": rid}} for rid in ids]}]})
                if outside:
                    with self.assertRaisesRegex(ValueError, "outside"):
                        preflight.check_dev_state(self.env, True)
                else:
                    preflight.check_dev_state(self.env, True)

    def test_destroy_skips_capacity_checks(self):
        with patch.object(preflight, "config", return_value=self.env), patch.object(preflight, "az"), patch.object(
                preflight, "check_identity"), patch.object(preflight, "group_exists", return_value=True), patch.object(
                preflight, "check_dev_state") as state, patch.object(preflight, "check_capacity") as capacity:
            preflight.run("destroy")
            state.assert_called_once_with(self.env, True)
            capacity.assert_not_called()

    def test_address_space(self):
        preflight.validate_network(self.env)
        for key, bad in (("subnet", "10.40.0.0/30"), ("services", "10.40.0.0/16"),
                         ("pods", "10.42.0.0/24"), ("dns", "10.41.0.1"),
                         ("connected_ranges", ["10.40.4.0/24"])):
            with self.subTest(key=key), self.assertRaises(ValueError):
                preflight.validate_network(dict(self.env, network=dict(self.env["network"], **{key: bad})))

    def test_capacity(self):
        family = "standardDDSv4Family"
        skus = [dict(name="Standard_D4ds_v4", family=family, restrictions=[],
                     capabilities=node_capabilities())]
        usage = [dict(name=dict(value=k), limit=12, currentValue=4) for k in ("cores", family)]
        preflight.check_capacity(self.env, skus, usage)
        string_usage = [dict(q, limit="12", currentValue="4") for q in usage]
        preflight.check_capacity(self.env, skus, string_usage)
        string_usage[1]["currentValue"] = "5"
        with self.assertRaisesRegex(ValueError, "7 available"):
            preflight.check_capacity(self.env, skus, string_usage)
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

    def test_dev_target_without_pipeline_variables(self):
        target = self.env["azure"]
        with patch.dict(os.environ, {}, clear=True):
            preflight.check_identity(dict(tenantId=target["tenant_id"], id=target["subscription_id"],
                                          state="Enabled"), self.env)

    def test_invalid_target(self):
        for key in ("subscription_id", "tenant_id"):
            for bad in (None, "bad", "00000000-0000-0000-0000-000000000000"):
                target = dict(self.env["azure"], **{key: bad})
                with self.subTest(key=key, bad=bad), self.assertRaisesRegex(ValueError, key):
                    preflight.expected_identity({"azure": target})

    def test_wrong_azure_account(self):
        target = self.env["azure"]
        account = dict(tenantId=target["tenant_id"], id=target["subscription_id"], state="Enabled")
        for field in ("id", "tenantId"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                preflight.check_identity(dict(account, **{field: "00000000-0000-0000-0000-000000000000"}),
                                         self.env)

    def test_price_selection(self):
        row = dict(currencyCode="EUR", type="Consumption", unitOfMeasure="1 Hour",
                   tierMinimumUnits=0, productName="Linux", meterName="D4ds v4",
                   meterId="test", retailPrice=1)
        def synthetic(region, service, predicate):
            if service == "Virtual Machines":
                self.assertIn(self.env["capacity"]["vm_size"], predicate)
                return [row, dict(row, productName="Windows")]
            return []
        self.env["cost"]["pipeline_monthly_eur"] = 0
        body, review = cost.report(self.env, synthetic)
        self.assertIn("**Priced subtotal** | 0.00 | 20.00 | 730.00", body)
        self.assertTrue(review)
        with self.assertRaises(ValueError):
            cost.select([row, row], "D4ds v4", "1 Hour")

    def test_budget_warning_only_above_threshold_with_all_rates(self):
        self.env["cost"].update(pipeline_monthly_eur=30, threshold_eur=30)
        with patch.dict(cost.METERS, {}, clear=True):
            body, warnings = cost.report(self.env)
            self.assertIn("Excludes bandwidth", body)
            self.assertEqual(warnings, [])
            self.env["cost"]["pipeline_monthly_eur"] = 31
            _, warnings = cost.report(self.env)
            self.assertEqual(warnings, ["20-hour subtotal exceeds EUR 30."])

    def test_unavailable_prices_require_review(self):
        def offline(*args):
            raise TimeoutError()
        body, review = cost.report(self.env, offline)
        self.assertTrue(review)
        self.assertIn("Linux nodes (TimeoutError)", body)

    def test_plan_checks_registry_name(self):
        tenant, sub = self.env["azure"]["tenant_id"], self.env["azure"]["subscription_id"]
        family = "standardDDSv4Family"
        responses = {
            ("account", "show"): dict(tenantId=tenant, id=sub, state="Enabled"),
            ("provider", "show"): dict(registrationState="Registered"),
            ("group", "exists"): False,
            ("vm", "list-skus"): [dict(name="Standard_D4ds_v4", family=family,
                                     restrictions=[], capabilities=node_capabilities())],
            ("vm", "list-usage"): [dict(name=dict(value=k), limit=10, currentValue=0)
                                   for k in ("cores", family)],
            ("aks", "get-versions"): dict(values=[dict(patchVersions={"1.34.0": {}})]),
            ("acr", "check-name"): dict(nameAvailable=True),
        }

        def fake(*args):
            return responses[args[:2]]

        with patch.dict(os.environ, TF_VAR_kubernetes_version="1.34.0"), patch.object(
                preflight, "az", fake), patch.object(preflight, "check_dev_state"):
            preflight.run("plan")
            for value in ("$(aksVersion)", "", "1.34", "1.35.0"):
                with self.subTest(value=value), patch.dict(os.environ, TF_VAR_kubernetes_version=value):
                    with self.assertRaisesRegex(ValueError, "aksVersion.*westeurope.*1.34.0"):
                        preflight.run("plan")
            responses[("acr", "check-name")]["nameAvailable"] = False
            with self.assertRaisesRegex(ValueError, "Registry name unavailable"):
                preflight.run("plan")

    def test_storage_prices_use_independent_region(self):
        self.env["state"]["storage_region"] = "northeurope"
        calls = []

        def capture(region, service, predicate):
            calls.append((service, region))
            return []

        cost.report(self.env, capture)
        self.assertIn(("Storage", "northeurope"), calls)
        self.assertIn(("Virtual Machines", "westeurope"), calls)
