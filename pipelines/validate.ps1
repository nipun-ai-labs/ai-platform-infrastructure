#requires -Version 7.3
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$env:CHECKPOINT_DISABLE = '1'
Push-Location (Join-Path $PSScriptRoot '..')
try {
    terraform version
    $python = if ($IsWindows) { "python" } else { "python3" }
    Push-Location pipelines/scripts
    try {
        & $python -B -m unittest discover -s ../tests -v
    } finally {
        Pop-Location
    }
    ./terraform/Write-BackendConfig.ps1 -Target bootstrap -CheckOnly
    ./terraform/Write-BackendConfig.ps1 -Target dev -CheckOnly
    terraform fmt -check -diff -recursive terraform
    foreach ($root in 'bootstrap', 'modules/platform', 'environments/dev') {
        $path = "-chdir=terraform/$root"
        terraform $path init -backend=false -input=false -lockfile=readonly
        terraform $path validate
        if ($root -ne 'environments/dev') {
            terraform $path test
        }
    }
} finally {
    Pop-Location
}
