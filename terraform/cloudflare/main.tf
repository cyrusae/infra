# The Cloudflare side of the tunnel: the tunnel itself, its hostname rules, and
# each hostname's Access application and DNS record. The program that connects to
# it runs in the cluster (apps/cloudflared).
#
# This is Terraform and not Flux because none of it is a Kubernetes object, and
# because it sits above the cluster. See README.md.

# ── Who gets through ─────────────────────────────────────────────────────────
# Reusable policies. The portal's own applications use "owner" too, by hand, so
# changing it changes who can use the Claude connector.

resource "cloudflare_zero_trust_access_policy" "claude_portal" {
  account_id = var.account_id
  name       = "claude-mcp token"
  decision   = "non_identity" # the dashboard calls this Service Auth
  include    = [{ service_token = { token_id = var.portal_service_token_id } }]
}

resource "cloudflare_zero_trust_access_policy" "owner" {
  account_id = var.account_id
  name       = "email PIN"
  decision   = "allow"
  include    = [for e in var.owner_emails : { email = { email = e } }]
}

locals {
  # What `policy` in hostnames.tf can be. Anything else fails the plan.
  policy_ids = {
    claude_portal = cloudflare_zero_trust_access_policy.claude_portal.id
    owner         = cloudflare_zero_trust_access_policy.owner.id
  }
}

# ── The lock on each hostname ────────────────────────────────────────────────

resource "cloudflare_zero_trust_access_application" "hostname" {
  for_each = local.hostnames

  account_id       = var.account_id
  name             = each.key
  type             = "self_hosted"
  domain           = "${each.key}.${local.zone}"
  destinations     = [{ type = "public", uri = "${each.key}.${local.zone}" }]
  session_duration = "24h"

  policies = [{
    id         = local.policy_ids[each.value.policy]
    precedence = 1
  }]
}

# ── The tunnel ───────────────────────────────────────────────────────────────

resource "cloudflare_zero_trust_tunnel_cloudflared" "this" {
  account_id = var.account_id
  name       = var.tunnel_name
  config_src = "cloudflare" # its rules live at Cloudflare, not in a file
}

resource "cloudflare_zero_trust_tunnel_cloudflared_config" "this" {
  account_id = var.account_id
  tunnel_id  = cloudflare_zero_trust_tunnel_cloudflared.this.id
  source     = "cloudflare"

  config = {
    ingress = concat(
      [for name, h in local.hostnames : {
        hostname = "${name}.${local.zone}"
        # Traefik, by its in-cluster name. Everything Traefik does for a hostname
        # (paths, basic auth) keeps working, and the apps' NetworkPolicies, which
        # let in only Traefik, don't change.
        service = "https://traefik.traefik.svc.cluster.local"
        origin_request = {
          # The name on the certificate Traefik serves for this hostname.
          origin_server_name = "${name}.${local.zone}"
          # The second lock: cloudflared refuses a request without this
          # application's signed token, even if the application is gone.
          access = {
            required  = true
            team_name = var.team_name
            aud_tag   = [cloudflare_zero_trust_access_application.hostname[name].aud]
          }
        }
      }],
      [{ service = "http_status:404" }],
    )
  }
}

# ── The name ─────────────────────────────────────────────────────────────────
# Last, so a name can't lead anywhere before its lock and its rule exist.

resource "cloudflare_dns_record" "hostname" {
  for_each = local.hostnames

  zone_id = var.zone_id
  name    = "${each.key}.${local.zone}"
  type    = "CNAME"
  proxied = true
  ttl     = 1 # automatic; the only value a proxied record can have
  content = "${ {
    old = var.old_tunnel_id
    new = cloudflare_zero_trust_tunnel_cloudflared.this.id
  }[each.value.tunnel]}.cfargotunnel.com"

  depends_on = [
    cloudflare_zero_trust_access_application.hostname,
    cloudflare_zero_trust_tunnel_cloudflared_config.this,
  ]
}
