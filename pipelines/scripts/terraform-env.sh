# Source in each AzureCLI task to use its service connection.
set -euo pipefail
umask 077
export ARM_CLIENT_ID="$servicePrincipalId" ARM_TENANT_ID="$tenantId"
export ARM_OIDC_AZURE_SERVICE_CONNECTION_ID="${AZURESUBSCRIPTION_SERVICE_CONNECTION_ID:?}"
export ARM_ADO_PIPELINE_SERVICE_CONNECTION_ID="$ARM_OIDC_AZURE_SERVICE_CONNECTION_ID"
export ARM_SUBSCRIPTION_ID
ARM_SUBSCRIPTION_ID=$(az account show --query id -o tsv)
