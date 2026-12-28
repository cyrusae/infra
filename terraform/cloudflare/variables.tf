# Values go in terraform.tfvars, which git ignores: this repo is public.
# Copy terraform.tfvars.example. The API token isn't here; the provider reads
# CLOUDFLARE_API_TOKEN from the environment.

variable "account_id" {
  description = "Cloudflare account ID."
  type        = string
}

variable "zone_id" {
  description = "Zone ID of dawnfire.casa."
  type        = string
}

variable "owner_emails" {
  description = "Who can sign in to hostnames whose policy is \"owner\". One-time PIN emails go here."
  type        = set(string)
  sensitive   = true

  validation {
    condition     = length(var.owner_emails) > 0
    error_message = "Give at least one address, or nobody can sign in."
  }
}

variable "portal_service_token_id" {
  description = "ID (a UUID) of the claude-mcp-portal service token. Not its Client ID or its secret."
  type        = string

  validation {
    condition     = can(regex("^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$", var.portal_service_token_id))
    error_message = "This is the token's UUID. The Client ID, which ends in .access, is a different value."
  }
}

variable "old_tunnel_id" {
  description = "UUID of the hand-made tunnel on Babbage, named \"nextcloud\". Goes away with it."
  type        = string
}

variable "tunnel_name" {
  description = "Name of the new tunnel. Must not match any tunnel already in the account."
  type        = string
  default     = "homelab"
}

variable "team_name" {
  description = "Zero Trust team name: <team_name>.cloudflareaccess.com."
  type        = string
  default     = "dawnfire"
}

# IDs of what already exists, so the first apply adopts it instead of making a
# second one (imports.tf). On a rebuild from nothing, leave these three out.

variable "existing_access_apps" {
  description = "Hostname label => ID of its hand-made Access application."
  type        = map(string)
  default     = {}
}

variable "existing_dns_records" {
  description = "Hostname label => ID of its hand-made DNS record."
  type        = map(string)
  default     = {}
}

variable "existing_policies" {
  description = "IDs of the two reusable policies that already exist: the service-token one and the email one."
  type = object({
    claude_portal = optional(string)
    owner         = optional(string)
  })
  default = {}
}
