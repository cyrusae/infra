terraform {
  required_providers {
    cloudflare = {
      source  = "cloudflare/cloudflare"
      version = "~> 5.30"
    }
  }
  required_version = ">= 1.14"
  backend "pg" {
    schema_name = "cloudflare"
  }
}

# Reads its API token from CLOUDFLARE_API_TOKEN (README, "What you supply").
provider "cloudflare" {}
