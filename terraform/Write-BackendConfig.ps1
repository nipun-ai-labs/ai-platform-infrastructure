#requires -Version 7.3
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidateSet('bootstrap', 'dev')]
    [string]$Target,
    [switch]$CheckOnly
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true

# Evaluate YAML in the parent directory without initializing either backend.
$dir = Join-Path $PSScriptRoot '../environments'
$expression = 'jsonencode(yamldecode(yamldecode(file("dev/variables.yml")).variables.infrastructure).state)'
$state = $expression | terraform "-chdir=$dir" console -no-color |
    ConvertFrom-Json | ConvertFrom-Json

if ($state.account -cnotmatch '^[a-z0-9]{3,24}$' -or
    $state.bootstrap_container -eq $state.container) {
    throw 'Check the storage account name and use distinct state containers.'
}

$bootstrap = $Target -eq 'bootstrap'
$config = [ordered]@{
    resource_group_name  = $state.resource_group
    storage_account_name = $state.account
    container_name       = if ($bootstrap) { $state.bootstrap_container } else { $state.container }
    key                  = if ($bootstrap) { $state.bootstrap_key } else { $state.key }
}
$lines = foreach ($item in $config.GetEnumerator()) {
    if ($item.Value -isnot [string] -or $item.Value -cnotmatch '^[a-zA-Z0-9._/-]+$') {
        throw "Invalid backend setting $($item.Key)"
    }
    '{0} = "{1}"' -f $item.Key, $item.Value
}
if ($CheckOnly) { return }

if ($bootstrap) {
    $file = Join-Path $PSScriptRoot 'bootstrap/backend.generated.tf'
    @('terraform {', '  backend "azurerm" {') +
        @($lines | ForEach-Object { "    $_" }) +
        @('    use_azuread_auth = true', '  }', '}') | Set-Content -LiteralPath $file
    terraform "-chdir=$PSScriptRoot/bootstrap" fmt backend.generated.tf
} else {
    $lines | Set-Content -LiteralPath (Join-Path $PSScriptRoot 'platform/dev.tfbackend')
}
