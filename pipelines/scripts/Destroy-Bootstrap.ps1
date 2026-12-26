# Called from Bootstrap.ps1 with the authenticated context and private temporary directory.
# Never destroy the storage account while using it as Terraform's backend.
function Assert-BackendEmpty {
    if ((az group exists -n $config.platform.resource_group -o tsv) -ne 'false') { throw 'Remove dev first' }
    $resources = az resource list -g $group -o json | ConvertFrom-Json -NoEnumerate
    if ($resources.Count -ne 1 -or $resources[0].id -ne $storageId) { throw 'Unexpected backend resource' }
    $keys = @{ $state.bootstrap_container = $state.bootstrap_key
               $state.container = $state.key
               $state.session_container = 'current-session' }
    $containers = az storage container list @auth --num-results '*' --query '[].name' -o tsv
    if (!$containers -or (Compare-Object @($keys.Keys) @($containers))) { throw 'Unexpected containers' }
    foreach ($container in $keys.Keys) {
        $blobs = az storage blob list @auth --container-name $container --num-results '*' -o json | ConvertFrom-Json
        foreach ($blob in $blobs) {
            if ($blob.name -cne $keys[$container] -or $blob.properties.lease.status -ne 'unlocked') {
                throw 'Unexpected or leased blob'
            }
            if ($container -eq $state.container) {
                $file = Join-Path $temp 'dev.tfstate'
                az storage blob download @auth --container-name $container --name $blob.name --file $file --overwrite -o none
                $dev = Get-Content -Raw $file | ConvertFrom-Json -AsHashtable
                if ($dev.resources -isnot [array] -or $dev.resources.Count) { throw 'Dev state is not empty' }
            }
        }
    }
}

$groupId = "/subscriptions/$($login.id)/resourceGroups/$group"
$storageId = "$groupId/providers/Microsoft.Storage/storageAccounts/$account"
$containersId = "$storageId/blobServices/default/containers"
$expected = @{
    'azurerm_resource_group.state' = $groupId
    'azurerm_storage_account.state' = $storageId
    'azurerm_storage_management_policy.plans' = "$storageId/managementPolicies/default"
    'azurerm_storage_container.state' = "$containersId/$($state.container)"
    'azurerm_storage_container.bootstrap' = "$containersId/$($state.bootstrap_container)"
    'azurerm_storage_container.sessions' = "$containersId/$($state.session_container)"
}
Assert-BackendEmpty
Copy-Item terraform/bootstrap/versions.tf, terraform/bootstrap/.terraform.lock.hcl $temp
# The isolated destroy root has no main.tf. Give its provider the same reviewed Azure IDs.
@{ locals = @{ env = @{ azure = $config.azure } } } |
    ConvertTo-Json -Depth 5 | Set-Content (Join-Path $temp 'identity.tf.json')
terraform "-chdir=$temp" init -lockfile=readonly
$snapshot = terraform $root state pull | Out-String
$snapshot | Set-Content (Join-Path $temp 'terraform.tfstate')
terraform "-chdir=$temp" plan -destroy -lock-timeout=2m "-out=$plan"
$data = terraform "-chdir=$temp" show -json $plan | ConvertFrom-Json -AsHashtable
if (!$data.complete -or $data.errored) { throw 'Incomplete destroy plan' }
foreach ($item in $data.resource_changes) {
    if (!$expected.ContainsKey($item.address) -or ($item.change.actions -join ',') -ne 'delete' -or
        $item.change.before.id -ne $expected[$item.address]) { throw 'Unexpected deletion target' }
    $expected.Remove($item.address)
}
if ($expected.Count) { throw 'Incomplete backend inventory' }
Assert-BackendEmpty
if ((terraform $root state pull | Out-String) -cne $snapshot) { throw 'Bootstrap state changed' }
terraform "-chdir=$temp" apply -lock-timeout=2m $plan
if ((az group exists -n $group -o tsv) -ne 'false') { throw 'Backend group still exists' }
