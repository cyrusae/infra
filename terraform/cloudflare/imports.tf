# Adopts what was made by hand. Keeping the same Access applications keeps their
# AUD tags, which the old tunnel's config.yml and belt both check, so nothing has
# to be resealed or re-registered. Once applied, these do nothing.

import {
  for_each = toset(var.existing_policies.claude_portal[*])
  to       = cloudflare_zero_trust_access_policy.claude_portal
  id       = "${var.account_id}/${each.value}"
}

import {
  for_each = toset(var.existing_policies.owner[*])
  to       = cloudflare_zero_trust_access_policy.owner
  id       = "${var.account_id}/${each.value}"
}

import {
  for_each = var.existing_access_apps
  to       = cloudflare_zero_trust_access_application.hostname[each.key]
  id       = "accounts/${var.account_id}/${each.value}"
}

import {
  for_each = var.existing_dns_records
  to       = cloudflare_dns_record.hostname[each.key]
  id       = "${var.zone_id}/${each.value}"
}
