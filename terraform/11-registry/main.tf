# Docker Registry — private image registry at registry.dawnfire.casa.
#
# Apply order: Layer 5, step 2. After pihole/.
#
# Basic auth (htpasswd). Reachable only via Traefik Ingress on the LAN or
# Tailscale (Pi-hole DNS). Clients: `docker login registry.dawnfire.casa`;
# k3s nodes get the login from ansible/roles/k3s_registry (registries.yaml).
#
# Images are stored on longhorn-bulk (single replica) — registry images can be
# rebuilt from source if lost, so durability trades off for storage efficiency.
# Bump to longhorn-duplicate if you accumulate images that are slow to rebuild.

resource "kubernetes_namespace_v1" "dawnfire" {
  metadata {
    name = var.namespace
  }
}

# htpasswd file for basic auth. The value is the output of
#   htpasswd -nbB <user> '<password>'
# (bcrypt is the only hash registry:2 accepts). Passed in as a variable rather
# than hashed here: Terraform's bcrypt() salts afresh on every plan, which would
# show a change and restart the registry on every apply.
resource "kubernetes_secret_v1" "registry_htpasswd" {
  metadata {
    name      = "registry-htpasswd"
    namespace = kubernetes_namespace_v1.dawnfire.metadata[0].name
  }

  data = {
    htpasswd = var.registry_htpasswd
  }
}

resource "kubernetes_persistent_volume_claim_v1" "registry_data" {
  metadata {
    name      = "registry-data"
    namespace = kubernetes_namespace_v1.dawnfire.metadata[0].name
  }

  spec {
    access_modes       = ["ReadWriteOnce"]
    storage_class_name = var.storage_class

    resources {
      requests = {
        storage = var.storage_size
      }
    }
  }
}

resource "kubernetes_deployment_v1" "registry" {
  metadata {
    name      = "registry"
    namespace = kubernetes_namespace_v1.dawnfire.metadata[0].name
    labels = {
      app = "registry"
    }
  }

  spec {
    replicas = 1

    selector {
      match_labels = {
        app = "registry"
      }
    }

    template {
      metadata {
        labels = {
          app = "registry"
        }
        # registry:2 reads htpasswd at startup; a new login rolls the pod.
        annotations = {
          "checksum/htpasswd" = nonsensitive(sha256(var.registry_htpasswd))
        }
      }

      spec {
        container {
          name  = "registry"
          image = "registry:2"

          env {
            name  = "REGISTRY_STORAGE_FILESYSTEM_ROOTDIRECTORY"
            value = "/var/lib/registry"
          }

          env {
            name  = "REGISTRY_AUTH"
            value = "htpasswd"
          }

          env {
            name  = "REGISTRY_AUTH_HTPASSWD_REALM"
            value = "dawnfire registry"
          }

          env {
            name  = "REGISTRY_AUTH_HTPASSWD_PATH"
            value = "/auth/htpasswd"
          }

          port {
            container_port = 5000
            protocol       = "TCP"
          }

          volume_mount {
            name       = "registry-data"
            mount_path = "/var/lib/registry"
          }

          volume_mount {
            name       = "htpasswd"
            mount_path = "/auth"
            read_only  = true
          }
        }

        volume {
          name = "registry-data"
          persistent_volume_claim {
            claim_name = kubernetes_persistent_volume_claim_v1.registry_data.metadata[0].name
          }
        }

        volume {
          name = "htpasswd"
          secret {
            secret_name = kubernetes_secret_v1.registry_htpasswd.metadata[0].name
          }
        }
      }
    }
  }
}

resource "kubernetes_service_v1" "registry" {
  metadata {
    name      = "registry"
    namespace = kubernetes_namespace_v1.dawnfire.metadata[0].name
  }

  spec {
    selector = {
      app = "registry"
    }

    type = "ClusterIP"

    port {
      port        = 5000
      target_port = 5000
      protocol    = "TCP"
    }
  }
}

resource "kubernetes_ingress_v1" "registry" {
  metadata {
    name      = "registry"
    namespace = kubernetes_namespace_v1.dawnfire.metadata[0].name
    annotations = {
      "cert-manager.io/cluster-issuer"                   = var.cert_issuer
      "traefik.ingress.kubernetes.io/router.middlewares" = "traefik-redirect-to-https@kubernetescrd"
      # Homepage service discovery annotations
      "gethomepage.dev/enabled"     = "true"
      "gethomepage.dev/name"        = "Registry"
      "gethomepage.dev/description" = "Private Docker image registry"
      "gethomepage.dev/group"       = "Infrastructure"
      "gethomepage.dev/icon"        = "docker.png"
      "gethomepage.dev/href"        = "https://${var.hostname}"
    }
  }

  spec {
    ingress_class_name = "traefik"

    tls {
      hosts       = [var.hostname]
      secret_name = "registry-tls"
    }

    rule {
      host = var.hostname

      http {
        path {
          path      = "/"
          path_type = "Prefix"

          backend {
            service {
              name = kubernetes_service_v1.registry.metadata[0].name
              port {
                number = 5000
              }
            }
          }
        }
      }
    }
  }
}
