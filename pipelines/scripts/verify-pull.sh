#!/usr/bin/env bash
# Runs only with the protected dev connection on a hosted agent.
set -euo pipefail
umask 077
export KUBECONFIG="$(mktemp)"
trap 'rm -f -- "$KUBECONFIG"' EXIT
config=$(echo 'jsonencode(yamldecode(file("dev/variables.yml")))' |
  terraform -chdir=terraform/environments console -no-color | jq -r 'fromjson')
rg=$(jq -r '.platform.resource_group' <<< "$config")
cluster=$(jq -r '.platform.cluster' <<< "$config")
namespace=$(jq -r '.verification_namespace' <<< "$config")
registry=$(jq -r '.platform.registry' <<< "$config")
[[ "$namespace" =~ ^[a-z][a-z0-9-]+$ && "$namespace" != default && "$namespace" != kube-* ]]
[[ "$SMOKE_IMAGE" =~ ^[a-z0-9]+\.azurecr\.io/platform/pull-check@sha256:[0-9a-f]{64}$ ]]
[[ "${SMOKE_IMAGE%%.*}" == "$registry" ]]
az account show -o json | jq -e --argjson target "$config" \
  '(.tenantId | ascii_downcase) == ($target.azure.tenant_id | ascii_downcase) and
   (.id | ascii_downcase) == ($target.azure.subscription_id | ascii_downcase)' >/dev/null
az aks get-credentials -g "$rg" -n "$cluster" --file "$KUBECONFIG" --overwrite-existing --format exec
kubelogin convert-kubeconfig -l azurecli
export KUBECTL_CONTEXT="$cluster"
k() { kubectl --context "$KUBECTL_CONTEXT" --request-timeout=30s "$@"; }
k get nodes -o json | jq -e --argjson count "$(jq .capacity.nodes <<< "$config")" '
  (.items | length) == $count and all(.items[];
    any(.status.conditions[]; .type == "Ready" and .status == "True"))'
k get services -A -o json | jq -e 'all(.items[];
  .spec.type != "LoadBalancer" and .spec.type != "NodePort" and ((.spec.externalIPs // []) | length) == 0)'
k get ingress -A -o json | jq -e '.items | length == 0'
pod="pull-check-$BUILD_BUILDID"
cleanup() {
  local rc=$?
  k -n "$namespace" delete pod "$pod" --ignore-not-found --wait=false || rc=1
  rm -f -- "$KUBECONFIG"
  exit "$rc"
}
k create -f - <<EOF
apiVersion: v1
kind: Pod
metadata:
  name: $pod
  namespace: $namespace
spec:
  restartPolicy: Never
  activeDeadlineSeconds: 120
  automountServiceAccountToken: false
  securityContext:
    runAsNonRoot: true
    runAsUser: 65532
    seccompProfile:
      type: RuntimeDefault
  containers:
    - name: probe
      image: $SMOKE_IMAGE
      imagePullPolicy: Always
      command: ["/bin/sh", "-c", "exit 0"]
      securityContext:
        readOnlyRootFilesystem: true
        allowPrivilegeEscalation: false
        capabilities:
          drop: ["ALL"]
      resources:
        requests: {cpu: 10m, memory: 16Mi, ephemeral-storage: 16Mi}
        limits: {cpu: 100m, memory: 64Mi, ephemeral-storage: 64Mi}
EOF
trap cleanup EXIT
k wait -n "$namespace" --for=jsonpath='{.status.phase}'=Succeeded "pod/$pod" --timeout=150s
k get pod -n "$namespace" "$pod" -o json | jq -e --arg image "$SMOKE_IMAGE" '
  ((.spec.imagePullSecrets // []) | length) == 0 and
  (.spec.containers | length) == 1 and .spec.containers[0].image == $image and
  .spec.containers[0].imagePullPolicy == "Always" and
  .status.containerStatuses[0].state.terminated.exitCode == 0'
echo "Ready nodes, internal services and private image pull verified."
