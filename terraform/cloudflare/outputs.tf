output "tunnel_id" {
  description = "The new tunnel's UUID. Used once, to fetch its token (README step 4)."
  value       = cloudflare_zero_trust_tunnel_cloudflared.this.id
}

output "aud_tags" {
  description = "Each hostname's Access audience tag. belt's goes into belt-secrets as BELT_PANEL_ACCESS_AUD."
  value       = { for name, app in cloudflare_zero_trust_access_application.hostname : name => app.aud }
}

output "on_new_tunnel" {
  description = "Hostnames moved so far."
  value       = [for name, h in local.hostnames : name if h.tunnel == "new"]
}
