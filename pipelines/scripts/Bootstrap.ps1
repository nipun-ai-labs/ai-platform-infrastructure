param(
    [Parameter(Mandatory)]
    [ValidateSet('init', 'plan', 'apply', 'destroy', 'verify')]
    [string]$Operation,
    [switch]$RequireExisting
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$config = 'jsonencode(yamldecode(yamldecode(file("dev/variables.yml")).variables.infrastructure))' |
    terraform -chdir=environments console -no-color | ConvertFrom-Json | ConvertFrom-Json
$state = $config.state
$group = $state.resource_group
$account = $state.account
$login = az account show -o json | ConvertFrom-Json
if ($login.id -ne $config.azure.subscription_id -or $login.tenantId -ne $config.azure.tenant_id -or
    $login.state -ne 'Enabled') { throw 'Unexpected Azure subscription or tenant' }

$env:ARM_CLIENT_ID = $env:servicePrincipalId
$env:ARM_TENANT_ID = $login.tenantId
$env:ARM_SUBSCRIPTION_ID = $login.id
$env:ARM_OIDC_AZURE_SERVICE_CONNECTION_ID = $env:AZURESUBSCRIPTION_SERVICE_CONNECTION_ID
$env:ARM_ADO_PIPELINE_SERVICE_CONNECTION_ID = $env:AZURESUBSCRIPTION_SERVICE_CONNECTION_ID
$auth = @('--account-name', $account, '--auth-mode', 'login')
$root = '-chdir=terraform/bootstrap'

function Get-BootstrapBlobStatus {
    az storage blob exists @auth --container-name $state.bootstrap_container --name $state.bootstrap_key --query exists -o tsv
}

if ($Operation -eq 'init') {
    $present = az group exists -n $group -o tsv
    if ($present -eq 'true') {
        $location = az group show -n $group --query location -o tsv
        if ($location -ne $config.region) { throw 'Unexpected backend group region' }
        az storage account show -g $group -n $account -o none
        if ((Get-BootstrapBlobStatus) -ne 'true') { throw 'Missing bootstrap state. See docs/setup.md.' }
        ./terraform/Write-BackendConfig.ps1 -Target bootstrap
    } elseif ($present -ne 'false' -or $RequireExisting) {
        throw 'Backend group unavailable'
    } else {
        $available = az storage account check-name -n $account --query nameAvailable -o tsv
        if ($available -ne 'true') { throw 'Storage account name unavailable' }
    }
    terraform $root init -lockfile=readonly
    return
}

if ($Operation -eq 'verify') {
    if ((Get-BootstrapBlobStatus) -ne 'true') { throw 'Remote bootstrap state missing' }
    terraform $root plan -lock-timeout=2m -detailed-exitcode
    if ($LASTEXITCODE -eq 2) { throw 'Bootstrap configuration still has pending changes' }
    return
}

$remote = Test-Path -LiteralPath 'terraform/bootstrap/backend.generated.tf'
if ((az group exists -n $group -o tsv) -ne $remote.ToString()) { throw 'Backend presence changed after init' }
if ($remote -and (Get-BootstrapBlobStatus) -ne 'true') { throw 'Missing bootstrap state' }
if ($Operation -eq 'plan') {
    terraform $root plan -lock-timeout=2m
    return
}

$temp = Join-Path $env:AGENT_TEMPDIRECTORY ([guid]::NewGuid().ToString())
New-Item -ItemType Directory -Path $temp | Out-Null
if ($IsLinux) { chmod 700 -- $temp }
$plan = Join-Path $temp 'backend.tfplan'
try {
    if ($Operation -eq 'destroy') {
        if (!$remote) { throw 'Backend group unavailable' }
        . "$PSScriptRoot/Destroy-Bootstrap.ps1"
        return
    }

    terraform $root plan -lock-timeout=2m "-out=$plan"
    $data = terraform $root show -json $plan | ConvertFrom-Json -AsHashtable
    if (!$data.complete -or $data.errored) { throw 'Incomplete bootstrap plan' }
    foreach ($item in $data.resource_changes) {
        if (($item.change.actions -join ',') -eq 'no-op') { continue }
        if (($item.change.actions -join ',') -ne 'create' -or
            ($remote -and $item.address -ne 'azurerm_storage_container.sessions')) {
            throw "Unexpected backend change to $($item.address)"
        }
    }
    terraform $root apply -lock-timeout=2m $plan
    if (!$remote) {
        if ((Get-BootstrapBlobStatus) -ne 'false') { throw 'Refusing to overwrite bootstrap state' }
        ./terraform/Write-BackendConfig.ps1 -Target bootstrap
        terraform $root init -lockfile=readonly -migrate-state -force-copy
    }
} finally {
    Remove-Item -LiteralPath $temp -Recurse -Force
}
