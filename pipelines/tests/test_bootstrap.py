"""Exercise the actual AzureCLI step with offline commands in a disposable workspace."""
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path


MOCKS = r"""
$env:AGENT_TEMPDIRECTORY = $PWD.Path
$global:applied = $global:migrated = $false
function az {
    switch -Wildcard ($args -join ' ') {
        'account show *' { '{"id":"sub","tenantId":"tenant","state":"Enabled"}' }
        'group exists -n dev *' { return [string]($scenario -eq 'live') }
        'group exists *' { [string](!$global:applied -and $scenario -notin 'fresh','collision') }
        'group show *' { 'west' }
        'storage account show *' { }
        'storage account check-name *' { 'true' }
        'storage blob exists *' { [string]($global:migrated -or $scenario -notin 'fresh','missing') }
        'resource list *' { ConvertTo-Json -InputObject @(@{id=$storageId}) }
        'storage container list *' { 'boot','state','sessions' }
        'storage blob list *' {
            if ($scenario -eq 'extra') { '[{"name":"unexpected"}]' }
            elseif ($scenario -eq 'tracked' -and $args -contains 'state') {
                '[{"name":"dev.tfstate","properties":{"lease":{"status":"unlocked"}}}]'
            } else { '[]' }
        }
        'storage blob download *' {
            '{"resources":[{}]}' | Set-Content $args[([array]::IndexOf($args, '--file') + 1)]
        }
        default { throw "Unexpected az call $args" }
    }
}
function terraform {
    "tf $args" | Add-Content calls
    switch ($args[1]) {
        console {
            $cfg = @{azure=@{subscription_id='sub';tenant_id='tenant'};region='west';platform=@{resource_group='dev'}
                     state=@{resource_group='backend';account='store';bootstrap_container='boot';bootstrap_key='boot.tfstate'
                             container='state';key='dev.tfstate';session_container='sessions'}}
            $cfg | ConvertTo-Json -Compress | ConvertTo-Json
        }
        init { if ($args -contains '-migrate-state') { $global:migrated = $true } }
        validate { }
        plan { }
        state { '{"resources":[]}' }
        show {
            $changes = @()
            if ($Operation -eq 'destroy') {
                foreach ($entry in $expected.GetEnumerator()) {
                    $id = if ($scenario -eq 'wrong') { 'wrong' } else { $entry.Value }
                    $changes += @{address=$entry.Key;change=@{actions=@('delete');before=@{id=$id}}}
                }
            }
            @{complete=$true;resource_changes=$changes} | ConvertTo-Json -Depth 8
        }
        apply { $global:applied = $true }
        default { throw "Unexpected terraform call $args" }
    }
}
"""


class Bootstrap(unittest.TestCase):
    def run_step(self, action, scenario, error=None):
        yaml = (Path(__file__).parents[1] / "templates/bootstrap.yml").read_text()
        validation = textwrap.dedent(yaml.split("  - pwsh: |\n")[1].split("\n    displayName:")[0])
        script = Path(__file__).parents[1] / "scripts/Bootstrap.ps1"
        require_existing = " -RequireExisting" if action == "destroy" else ""
        body = f"& '{script}' -Operation init{require_existing}\n& '{script}' -Operation {action}"
        if action == "apply":
            body += f"\n& '{script}' -Operation verify"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            boot = root / "terraform/bootstrap"
            boot.mkdir(parents=True)
            for name in ("versions.tf", ".terraform.lock.hcl"):
                (boot / name).touch()
            (boot.parent / "Write-BackendConfig.ps1").write_text("param($Target, [switch]$CheckOnly)\nif (!$CheckOnly) { New-Item terraform/bootstrap/backend.generated.tf | Out-Null }")
            (root / "step.ps1").write_text(f"$scenario = '{scenario}'\n" + MOCKS + validation + "\n" + body)
            result = subprocess.run(["pwsh", "-NoProfile", "-File", "step.ps1"], cwd=root,
                                    text=True, capture_output=True)
            calls = (root / "calls").read_text()
            if " plan " in calls:
                self.assertLess(calls.index(" init -backend=false"), calls.index(" validate"))
                self.assertLess(calls.index(" validate"), calls.index(" init -lockfile=readonly"))
                self.assertLess(calls.index(" init -lockfile=readonly"), calls.index(" plan "))
            if error:
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(error, result.stderr)
            else:
                self.assertEqual(result.returncode, 0, result.stderr)
            return calls

    def test_plan_and_apply(self):
        for scenario in ("fresh", "existing"):
            with self.subTest(scenario=scenario):
                self.assertNotIn(" apply ", self.run_step("plan", scenario))
                calls = self.run_step("apply", scenario)
                self.assertLess(calls.index(" apply "), calls.index("-detailed-exitcode"))
                self.assertEqual("-migrate-state" in calls, scenario == "fresh")

    def test_state_protection(self):
        self.assertNotIn(" apply ", self.run_step("apply", "missing", "Missing bootstrap state"))
        self.assertNotIn("-migrate-state", self.run_step("apply", "collision", "Refusing to overwrite"))

    def test_destroy(self):
        for scenario, error in (("live", "Remove dev first"), ("extra", "Unexpected or leased blob"),
                                ("tracked", "Dev state is not empty"), ("wrong", "Unexpected deletion target")):
            with self.subTest(scenario=scenario):
                self.assertNotIn(" apply ", self.run_step("destroy", scenario, error))
        self.assertIn(" apply ", self.run_step("destroy", "existing"))
