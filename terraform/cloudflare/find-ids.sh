#!/usr/bin/env bash
# Prints a terraform.tfvars for this module, filled in from what's already in the
# Cloudflare account. Only reads; changes nothing. Its output holds your email
# address, so it goes in terraform.tfvars, which git ignores.
#
#   terraform/cloudflare/find-ids.sh > terraform/cloudflare/terraform.tfvars
#
# Needs curl, jq and CLOUDFLARE_API_TOKEN (README, "What you supply"). Problems
# are printed to the terminal, not into the file.
set -euo pipefail

ZONE=dawnfire.casa
OLD_TUNNEL=nextcloud              # the hand-made tunnel's name
PORTAL_TOKEN=claude-mcp-portal    # the service token the MCP portal sends
PORTAL_POLICY="claude-mcp token"  # the policy that lets it in
OWNER_POLICY="email PIN"          # the policy that lets you in

: "${CLOUDFLARE_API_TOKEN:?set it first}"
API=${CLOUDFLARE_BASE_URL:-https://api.cloudflare.com/client/v4}
here=$(cd "$(dirname "$0")" && pwd)

warn() { echo "CHECK: $*" >&2; }

# The token goes in through stdin so it never shows in the process list.
get() {
  local out
  out=$(printf 'header = "Authorization: Bearer %s"\n' "$CLOUDFLARE_API_TOKEN" \
    | curl -sS --config - "$API/$1") || { echo "no answer for $1" >&2; exit 1; }
  if [[ $(jq -r '.success' <<<"$out") != true ]]; then
    echo "Cloudflare refused $1: $(jq -c '.errors' <<<"$out")" >&2
    exit 1
  fi
  printf '%s' "$out"
}

# need <what> <value>: says so when a lookup by name found nothing, or two.
need() {
  [[ -n $2 && $2 != *$'\n'* ]] || warn "expected exactly one $1, found: ${2:-none}"
}

zone=$(get "zones?name=$ZONE")
zone_id=$(jq -r '.result[0].id // empty' <<<"$zone")
account_id=$(jq -r '.result[0].account.id // empty' <<<"$zone")
[[ -n $zone_id && -n $account_id ]] || { echo "can't see the zone $ZONE" >&2; exit 1; }

tunnels=$(get "accounts/$account_id/cfd_tunnel?is_deleted=false&per_page=100")
apps=$(get "accounts/$account_id/access/apps?per_page=100")
policies=$(get "accounts/$account_id/access/policies?per_page=100")
tokens=$(get "accounts/$account_id/access/service_tokens?per_page=100")
records=$(get "zones/$zone_id/dns_records?type=CNAME&per_page=500")

# A value for HCL: quoted, or null when there isn't one.
hcl() { if [[ -n $1 ]]; then printf '"%s"' "$1"; else printf null; fi; }

by_name() { jq -r --arg n "$2" '.result[] | select(.name == $n) | .id' <<<"$1"; }

old_id=$(by_name "$tunnels" "$OLD_TUNNEL");      need "tunnel named $OLD_TUNNEL" "$old_id"
token_id=$(by_name "$tokens" "$PORTAL_TOKEN");   need "service token named $PORTAL_TOKEN" "$token_id"
portal_id=$(by_name "$policies" "$PORTAL_POLICY"); need "reusable policy named $PORTAL_POLICY" "$portal_id"
owner_id=$(by_name "$policies" "$OWNER_POLICY");  need "reusable policy named $OWNER_POLICY" "$owner_id"
emails=$(jq -c --arg n "$OWNER_POLICY" \
  '[.result[] | select(.name == $n) | .include[]? | .email.email // empty]' <<<"$policies")

# Terraform rewrites this policy as "these addresses and nothing else", and hides
# it in the plan, so say here if it holds more than that.
[[ $(jq -r --arg n "$OWNER_POLICY" '[.result[] | select(.name == $n)
      | (.include // [] | map(select(.email == null))), .exclude // [], .require // []] | flatten | length' \
    <<<"$policies") == 0 ]] || warn "\"$OWNER_POLICY\" has rules besides email addresses; Terraform would drop them"

# Hostname labels with an active entry in hostnames.tf.
labels=$(sed -nE 's/^ +([a-z0-9-]+) += \{ policy = .*/\1/p' "$here/hostnames.tf")

apps_out="" records_out=""
for l in $labels; do
  host="$l.$ZONE"
  id=$(jq -r --arg h "$host" '.result[] | select(.type == "self_hosted" and .domain == $h) | .id' <<<"$apps")
  if [[ -n $id ]]; then apps_out+="  $l = \"$id\""$'\n'; else warn "$host has no Access application; Terraform will make one"; fi
  id=$(jq -r --arg h "$host" '.result[] | select(.name == $h) | .id' <<<"$records")
  if [[ -n $id ]]; then records_out+="  $l = \"$id\""$'\n'; else warn "$host has no CNAME; Terraform will make one"; fi
done

# Anything else that already goes through a tunnel and isn't in hostnames.tf.
while read -r host target; do
  [[ -n $host ]] || continue
  l=${host%".$ZONE"}
  grep -qx -- "$l" <<<"$labels" && continue
  if [[ $target == "$old_id.cfargotunnel.com" ]]; then
    warn "$host uses the old tunnel but isn't in hostnames.tf"
  else
    warn "$host points at another tunnel ($target)"
  fi
done < <(jq -r '.result[] | select(.content | endswith(".cfargotunnel.com")) | "\(.name) \(.content)"' <<<"$records")

cat <<EOF
account_id              = "$account_id"
zone_id                 = "$zone_id"
owner_emails            = $emails
portal_service_token_id = "$token_id"
old_tunnel_id           = "$old_id"

existing_policies = {
  claude_portal = $(hcl "$portal_id")
  owner         = $(hcl "$owner_id")
}

existing_access_apps = {
${apps_out}}

existing_dns_records = {
${records_out}}
EOF
