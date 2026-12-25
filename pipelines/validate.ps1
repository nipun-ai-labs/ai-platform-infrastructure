#requires -Version 7.3
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$env:CHECKPOINT_DISABLE = '1'
Push-Location (Join-Path $PSScriptRoot '..')
try {
    terraform version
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
