#!/usr/bin/env bash
# Seals the three Kubernetes Secrets that terraform/ used to create, from the
# values in secrets.env (now this script's input; Terraform no longer reads them). Values travel only through this
# process's environment and pipes; nothing is printed, written in plain text,
# or put on a command line (where `ps` could see it).
#
#   terraform/seal-secrets.sh --check   # compare secrets.env against the live Secrets
#   terraform/seal-secrets.sh           # write infrastructure/adopted-secrets/*.sealed.yaml
#
# Needs kubectl pointed at the cluster and kubeseal. Run from anywhere.
# Runbook: infrastructure/adopted-secrets/README.md
set -euo pipefail

cd "$(dirname "$0")/.."
ENV_FILE=terraform/secrets.env
OUT=infrastructure/adopted-secrets
MODE=${1:-seal}

[[ -f $ENV_FILE ]] || { echo "missing $ENV_FILE" >&2; exit 1; }
# shellcheck disable=SC1090
source "$ENV_FILE"

hash() { shasum -a 256 | cut -c1-12; }

# name  namespace  key  variable
adopt() {
  local name=$1 ns=$2 key=$3 var=$4
  if [[ -z ${!var:-} ]]; then
    echo "skip   $ns/$name: $var is empty in $ENV_FILE" >&2
    return
  fi

  if [[ $MODE == --check ]]; then
    # Hashes only. A mismatch means secrets.env has drifted from what's live,
    # and sealing it would change the running value.
    local want got
    want=$(printf '%s' "${!var}" | hash)
    got=$(kubectl get secret "$name" -n "$ns" -o "jsonpath={.data.$key}" | base64 --decode | hash)
    if [[ $want == "$got" ]]; then echo "match  $ns/$name"; else echo "DIFFERS $ns/$name"; fi
    return
  fi

  printf '%s' "${!var}" \
    | kubectl create secret generic "$name" --namespace "$ns" \
        --from-file="$key"=/dev/stdin --dry-run=client -o yaml \
    | kubeseal --format yaml \
        --controller-name sealed-secrets-controller --controller-namespace kube-system \
    > "$OUT/$name.sealed.yaml"
  echo "sealed $ns/$name -> $OUT/$name.sealed.yaml"
}

adopt cloudflare-api-token cert-manager api-token TF_VAR_cloudflare_api_token
adopt pihole-password      pihole       password  TF_VAR_pihole_password
adopt registry-htpasswd    dawnfire     htpasswd  TF_VAR_registry_htpasswd

# Not here on purpose:
#   grafana_admin_password, discord_webhook_url: Helm values in
#     08-prometheus-grafana, not Secrets. They move when kube-prometheus-stack
#     does (grafana.admin.existingSecret; Alertmanager reads a mounted file).
#   thanos_object_store_config: blank, so Terraform never made the Secret.
#   nextcloud_*: Nextcloud is being retired.
