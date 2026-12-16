# cert-manager — automatic TLS certificates via Let's Encrypt DNS-01 challenge (Cloudflare).
#
# Apply order: Layer 3, step 4. After metallb/.
# Traefik depends on cert-manager ClusterIssuers existing before it can issue certificates.
#
# Secret handling: the Cloudflare API token Secret (cert-manager/cloudflare-api-token,
# key api-token) is a SealedSecret applied by Flux from infrastructure/adopted-secrets/.
# Terraform only refers to it by name, so the token is no longer in Terraform state.

# This needs the same -target with CRDs.

resource "helm_release" "cert_manager" {
  name             = "cert-manager"
  repository       = "https://charts.jetstack.io"
  chart            = "cert-manager"
  version          = var.chart_version
  namespace        = var.namespace
  create_namespace = true

  wait    = true
  timeout = 300

  set = [{
    name  = "crds.enabled"
    value = "true"
  }]
}

# Cloudflare API token, used by cert-manager for the DNS-01 challenge.
# Token needs: Zone:Read + DNS:Edit on dawnfire.casa.
# The Secret is a SealedSecret owned by Flux (infrastructure/adopted-secrets/),
# adopted from this module on Dec 15 2026. cert-manager reads it for each
# challenge, so a rotated token needs no restart.
locals {
  cloudflare_secret_name = "cloudflare-api-token"
}

# Staging issuer — use this first to verify DNS-01 works without burning rate limits.
# Certificates issued by staging are not trusted by browsers (self-signed CA).
resource "kubernetes_manifest" "cluster_issuer_staging" {
  manifest = {
    apiVersion = "cert-manager.io/v1"
    kind       = "ClusterIssuer"
    metadata = {
      name = "letsencrypt-staging"
    }
    spec = {
      acme = {
        server = "https://acme-staging-v02.api.letsencrypt.org/directory"
        email  = var.acme_email
        privateKeySecretRef = {
          name = "letsencrypt-staging-account-key"
        }
        solvers = [
          {
            dns01 = {
              cloudflare = {
                apiTokenSecretRef = {
                  name = local.cloudflare_secret_name
                  key  = "api-token"
                }
              }
            }
          }
        ]
      }
    }
  }

  depends_on = [helm_release.cert_manager]
}

# Production issuer — use after staging confirms DNS-01 is working.
# Subject to Let's Encrypt rate limits (50 certs/domain/week).
resource "kubernetes_manifest" "cluster_issuer_prod" {
  manifest = {
    apiVersion = "cert-manager.io/v1"
    kind       = "ClusterIssuer"
    metadata = {
      name = "letsencrypt-prod"
    }
    spec = {
      acme = {
        server = "https://acme-v02.api.letsencrypt.org/directory"
        email  = var.acme_email
        privateKeySecretRef = {
          name = "letsencrypt-prod-account-key"
        }
        solvers = [
          {
            dns01 = {
              cloudflare = {
                apiTokenSecretRef = {
                  name = local.cloudflare_secret_name
                  key  = "api-token"
                }
              }
            }
          }
        ]
      }
    }
  }

  depends_on = [helm_release.cert_manager]
}
