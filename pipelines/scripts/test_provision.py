import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import provision as p


class PlanSafety(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "review.tfplan"
        self.path.write_bytes(b"synthetic plan")
        self.ctx = dict(BUILD_SOURCEVERSION="abc", BUILD_BUILDID="12", TF_VAR_subscription_id="sub",
                        TF_VAR_tenant_id="tenant", AKS_VERSION="1.34.0", REVIEW_JOB="job", REVIEW_TIME="100")
        self.ctx["REVIEW_HASH"] = p.fingerprint(self.path, "apply", 100, "job", self.ctx)

    def test_exact_plan(self):
        p.verify_review(self.path, "apply", self.ctx, 110)

    def test_expired_or_future(self):
        for now in (99, 3701):
            with self.assertRaises(ValueError):
                p.verify_review(self.path, "apply", self.ctx, now)

    def test_altered_plan(self):
        self.path.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            p.verify_review(self.path, "apply", self.ctx, 120)

    def test_mismatch(self):
        for key in self.ctx:
            with self.subTest(key=key), self.assertRaises(ValueError):
                p.verify_review(self.path, "apply", dict(self.ctx, **{key: "changed"}), 111)
        with self.assertRaises(ValueError):
            p.verify_review(self.path, "destroy", self.ctx, 112)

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
                p.bootstrap(dict(region="region", state=state), self.path)
            tf.assert_not_called()

    def test_execution_rechecks_drift_and_only_applies_original(self):
        env = dict(platform=dict(resource_group="dev"), state=dict(resource_group="backend", container="state", key="dev.tfstate"), region="region")
        self.ctx["REVIEW_JOB"] = "00000000-0000-0000-0000-000000000001"
        self.ctx["REVIEW_HASH"] = p.fingerprint(self.path, "apply", 100, self.ctx["REVIEW_JOB"], self.ctx)
        reviewed = dict(resource_changes=["original"])
        with patch.dict(p.os.environ, self.ctx), patch.object(p.time, "time", return_value=101), \
                patch.object(p, "group_exists", return_value=False), patch.object(p, "preflight"), \
                patch.object(p, "backend"), patch.object(p, "init"), patch.object(p, "exists", return_value=True), \
                patch.object(p, "storage") as storage, patch.object(p, "inspect", return_value=reviewed), \
                patch.object(p, "verify_platform") as verify, patch.object(p, "tf") as tf, \
                patch.object(p, "plan", side_effect=[dict(resource_changes=["drift"]), reviewed]):
            with self.assertRaisesRegex(ValueError, "changed after approval"):
                p.execute(env, self.path, "apply", "execute")
            tf.assert_not_called()
            self.assertEqual(storage.call_args.args[2], "delete")
            p.execute(env, self.path, "apply", "execute")
            tf.assert_called_once_with(p.DEV, "apply", "-lock-timeout=2m", str(self.path))
            verify.assert_called_once_with(env)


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
            p.bootstrap(dict(region="region", state=state), self.path)
        backend.assert_called_once_with("bootstrap")
        self.assertEqual([call.args[1] for call in tf.call_args_list],
                         ["init", "plan", "apply", "init", "state", "plan"])
        self.assertIn("-migrate-state", tf.call_args_list[3].args)

    def test_existing_dev_group_without_state_stops_before_init(self):
        env = dict(platform=dict(resource_group="dev"), state=dict(resource_group="backend",
                   container="state", key="dev.tfstate"), region="region")
        with patch.object(p, "group_exists", return_value=True), patch.object(p, "az", return_value=[]), \
                patch.object(p, "preflight"), patch.object(p, "backend"), patch.object(p, "exists", return_value=False), \
                patch.object(p, "init") as init:
            with self.assertRaisesRegex(ValueError, "without state"):
                p.execute(env, self.path, "plan", "plan")
            init.assert_not_called()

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
                        p.bootstrap(dict(region="region", state=state), self.path)
                    self.assertNotIn("apply", [call.args[1] for call in tf.call_args_list])
                else:
                    p.bootstrap(dict(region="region", state=state), self.path)
                    tf.assert_any_call(p.BOOT, "apply", str(self.path))
