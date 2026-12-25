import unittest
from datetime import datetime, timezone
from unittest.mock import patch

import lifecycle as power


def cluster(code, state="Succeeded"):
    return {"name": "example", "location": "region", "powerState": {"code": code},
            "provisioningState": state,
            "identity": {"userAssignedIdentities": {"control": {"principalId": "id"}}}}


ENV = {"state": {"account": "example", "container": "state", "bootstrap_container": "bootstrap",
                 "session_container": "sessions"},
       "platform": {"resource_group": "example", "cluster": "example"}, "region": "region"}


class Schedule(unittest.TestCase):
    def test_stop_after_teardown(self):
        with patch.dict(power.os.environ, BUILD_SOURCEBRANCH="refs/heads/main", BUILD_REASON="Manual",
                        REQUESTED_ACTION="stop"), patch.object(power, "config", return_value=ENV), \
                patch.object(power, "check_identity"), patch.object(power, "az"), \
                patch.object(power, "group_exists", return_value=False), patch.object(power, "reconcile") as run:
            power.main()
            run.assert_not_called()

    def test_exactly_one_stop_per_day(self):
        for month, day, hour in ((1, 15, 19), (7, 15, 18), (3, 29, 18), (10, 25, 19)):
            with self.subTest(month=month):
                stops = []
                for slot, utc in power.SLOTS.items():
                    now = datetime(2026, month, day, utc, tzinfo=timezone.utc)
                    # A scheduled run cannot be coerced into starting.
                    result = power.operation("Schedule", "start", slot, now)
                    self.assertIn(result, ("stop", "skip"))
                    if result == "stop":
                        stops.append(utc)
                self.assertEqual(stops, [hour])

    def test_deferred_stop_after_release(self):
        now = datetime(2026, 7, 2, 0, 15, tzinfo=timezone.utc)
        self.assertEqual(power.operation("Schedule", "status", "Amsterdam-18UTC", now), "stop")
        self.assertEqual(power.operation("Schedule", "status", "Amsterdam-19UTC", now), "skip")

    def test_untrusted_or_unknown_trigger(self):
        now = datetime.now(timezone.utc)
        for reason in ("PullRequest", "IndividualCI", "Schedule"):
            with self.assertRaises(ValueError):
                power.operation(reason, "start", "unknown", now)


@patch("lifecycle.time.sleep")
class Power(unittest.TestCase):
    def test_stop_rechecks_and_confirms(self, sleep):
        with patch.object(power, "az", side_effect=[cluster("Running", "Updating"),
                          cluster("Running"), None, cluster("Running", "Stopping"),
                          cluster("Stopped")]) as az:
            power.reconcile(ENV, "stop", "1")
        self.assertEqual([c.args[1] for c in az.call_args_list], ["show", "show", "stop", "show", "show"])

    def test_status_and_already_stopped_need_no_marker(self, sleep):
        for action in ("stop", "status"):
            with patch.object(power, "az", return_value=cluster("Stopped")) as az:
                power.reconcile(ENV, action, "1")
                self.assertEqual(az.call_count, 1)

    def test_start_rotates_session_and_confirms(self, sleep):
        with patch.object(power, "az", side_effect=[cluster("Stopped"), None,
                          {"metadata": {"session": "id-2"}}, None, cluster("Running")]) as az:
            power.reconcile(ENV, "start", "2")
        self.assertEqual(az.call_args_list[1].args[2], "upload")
        self.assertEqual(az.call_args_list[3].args[1], "start")

    def test_old_expiry_cannot_stop_new_session(self, sleep):
        with patch.object(power, "az", side_effect=[cluster("Running"),
                          {"metadata": {"session": "id-2"}}]) as az:
            power.reconcile(ENV, "expire", "1")
            self.assertEqual(az.call_count, 2)

    def test_current_expiry_stops(self, sleep):
        with patch.object(power, "az", side_effect=[cluster("Running"),
                          {"metadata": {"session": "id-2"}}, None, cluster("Stopped")]) as az:
            power.reconcile(ENV, "expire", "2")
            self.assertEqual(az.call_args_list[2].args[1], "stop")

    def test_unconfirmed_stop_fails(self, sleep):
        with patch.object(power, "az", side_effect=[cluster("Running"), None, cluster("Running")]):
            with self.assertRaises(TimeoutError):
                power.reconcile(ENV, "stop", "1", polls=2)
