import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import bootstrap as p


class PlanSafety(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "review.tfplan"
        self.path.write_bytes(b"synthetic plan")

    def test_routine_plan_policy(self):
        for actions in (["delete"], ["delete", "create"], ["create", "delete"], ["forget"]):
            item = dict(change=dict(actions=actions), address="module.platform.example")
            with self.subTest(actions=actions), self.assertRaises(ValueError):
                p.check_changes(dict(complete=True, resource_changes=[item]), False)
        p.check_changes(dict(complete=True, resource_changes=[dict(address="example", change=dict(actions=["create"]))]), False)
        with self.assertRaises(ValueError):
            p.check_changes(dict(complete=False), False)

    def test_destroy_policy(self):
        p.check_changes(dict(complete=True, resource_changes=[dict(change=dict(actions=["delete"]))]), True)
        with self.assertRaises(ValueError):
            p.check_changes(dict(complete=True, resource_changes=[dict(change=dict(actions=["update"]))]), True)

    def test_existing_account_without_state_fails_closed(self):
        state = dict(resource_group="group", account="account", bootstrap_container="private",
                     bootstrap_key="bootstrap.tfstate")
        with patch.object(p, "group_exists", return_value=True), patch.object(p, "az", side_effect=[
                          dict(registrationState="Registered"), [dict(name="account")],
                          dict(exists=False)]), patch.object(p, "tf") as tf:
            with self.assertRaisesRegex(ValueError, "Missing bootstrap state"):
                p.bootstrap(dict(region="region", state=state), self.path, apply=True)
            tf.assert_not_called()

    def test_bootstrap_defaults_to_plan_only(self):
        state = dict(resource_group="state", account="account", bootstrap_container="private",
                     bootstrap_key="bootstrap.tfstate")
        for present in (False, True):
            lookup = [dict(name="account")] if present else dict(nameAvailable=True)
            with self.subTest(present=present), patch.object(p, "group_exists", return_value=present), \
                    patch.object(p, "az", side_effect=[dict(registrationState="Registered"), lookup]), \
                    patch.object(p, "backend"), patch.object(p, "exists", return_value=True), \
                    patch.object(p, "inspect") as inspect, patch.object(p, "tf") as tf:
                p.bootstrap(dict(region="region", state=state), self.path)
                self.assertEqual([call.args[1] for call in tf.call_args_list], ["init", "plan"])
                inspect.assert_called_once_with(p.BOOT, self.path, False)

    def test_new_backend_group_is_created_before_migration(self):
        state = dict(resource_group="state", account="account", bootstrap_container="private",
                     bootstrap_key="bootstrap.tfstate")
        addresses = "\n".join(["azurerm_resource_group.state", "azurerm_storage_account.state",
                                "azurerm_storage_container.state", "azurerm_storage_container.bootstrap",
                                "azurerm_storage_container.sessions"])
        with patch("preflight.az", return_value=False), patch.object(p, "az", side_effect=[
                dict(registrationState="Registered"), dict(nameAvailable=True)]), \
                patch.object(p, "backend") as backend, patch.object(p, "inspect"), \
                patch.object(p, "exists", side_effect=[False, True]), patch.object(p, "tf", return_value=addresses) as tf:
            p.bootstrap(dict(region="region", state=state), self.path, apply=True)
        backend.assert_called_once_with("bootstrap")
        self.assertEqual([call.args[1] for call in tf.call_args_list],
                         ["init", "plan", "apply", "init", "state", "plan"])
        self.assertIn("-migrate-state", tf.call_args_list[3].args)

    def test_existing_backend_only_allows_session_container_creation(self):
        state = dict(resource_group="state", account="account", bootstrap_container="private",
                     bootstrap_key="bootstrap.tfstate")
        old = "\n".join(["azurerm_resource_group.state", "azurerm_storage_account.state",
                         "azurerm_storage_container.state", "azurerm_storage_container.bootstrap"])
        new = dict(address="azurerm_storage_container.sessions", change=dict(actions=["create"]))
        extra = dict(address="azurerm_storage_account.state", change=dict(actions=["update"]))
        for changes in ([new, extra], [new]):
            with self.subTest(changes=changes), patch.object(p, "group_exists", return_value=True), \
                    patch.object(p, "az", side_effect=[dict(registrationState="Registered"),
                                                      [dict(name="account")]]), \
                    patch.object(p, "exists", return_value=True), patch.object(p, "backend"), \
                    patch.object(p, "inspect", return_value=dict(resource_changes=changes)), \
                    patch.object(p, "tf", return_value=old) as tf:
                if extra in changes:
                    with self.assertRaisesRegex(ValueError, "Unexpected backend changes"):
                        p.bootstrap(dict(region="region", state=state), self.path, apply=True)
                    self.assertNotIn("apply", [call.args[1] for call in tf.call_args_list])
                else:
                    p.bootstrap(dict(region="region", state=state), self.path, apply=True)
                    tf.assert_any_call(p.BOOT, "apply", str(self.path))

class BackendDecommission(unittest.TestCase):
    def setUp(self):
        self.env = p.config()
        self.state = self.env["state"]

    def test_existing_dev_blocks_backend_destroy(self):
        with patch.object(p, "group_exists", return_value=True), patch.object(p, "az") as az:
            with self.assertRaisesRegex(ValueError, "Remove dev infrastructure"):
                p.check_backend_inventory(self.env, None)
            az.assert_not_called()

    def test_live_or_unexpected_blob_blocks_backend_destroy(self):
        state = self.state
        account = dict(name=state["account"], type="Microsoft.Storage/storageAccounts")
        containers = [dict(name=state[k]) for k in ("container", "session_container", "bootstrap_container")]
        for name, status in [(state["bootstrap_key"], "locked"), ("unknown", "unlocked")]:
            blob = dict(name=name, properties=dict(lease=dict(status=status)))
            with patch.object(p, "group_exists", return_value=False), \
                    patch.object(p, "az", side_effect=[[account], containers, [blob]]):
                with self.assertRaisesRegex(ValueError, "Unexpected or leased"):
                    p.check_backend_inventory(self.env, None)

    def test_nonempty_dev_state_blocks_backend_destroy(self):
        state = self.state
        account = dict(name=state["account"], type="Microsoft.Storage/storageAccounts")
        containers = [dict(name=state[k]) for k in ("container", "session_container", "bootstrap_container")]
        blob = dict(name=state["key"], properties=dict(lease=dict(status="unlocked")))
        with tempfile.TemporaryDirectory() as name, patch.object(p, "group_exists", return_value=False), \
                patch.object(p, "az", side_effect=[[account], containers, [], [blob]]), \
                patch.object(p, "storage", side_effect=lambda *args: Path(args[-1]).write_text('{"resources":[{}]}')):
            with self.assertRaisesRegex(ValueError, "still tracks"):
                p.check_backend_inventory(self.env, Path(name))

    def test_exact_backend_deletes_only(self):
        state = self.state
        group = f"/subscriptions/{self.env['azure']['subscription_id']}/resourceGroups/{state['resource_group']}"
        account = group + "/providers/Microsoft.Storage/storageAccounts/" + state["account"]
        container = account + "/blobServices/default/containers/"
        ids = {
            "azurerm_resource_group.state": group,
            "azurerm_storage_account.state": account,
            "azurerm_storage_management_policy.plans": account + "/managementPolicies/default",
            "azurerm_storage_container.state": container + state["container"],
            "azurerm_storage_container.bootstrap": container + state["bootstrap_container"],
            "azurerm_storage_container.sessions": container + state["session_container"],
        }
        changes = [dict(address=k, change=dict(actions=["delete"], before=dict(id=v))) for k, v in ids.items()]
        p.check_backend_deletes(self.env, dict(resource_changes=changes))
        with self.assertRaisesRegex(ValueError, "inventory"):
            p.check_backend_deletes(self.env, dict(resource_changes=changes + [dict(address="another")]))
        changes[0]["change"]["before"]["id"] = group + "-wrong"
        with self.assertRaisesRegex(ValueError, "target"):
            p.check_backend_deletes(self.env, dict(resource_changes=changes))
