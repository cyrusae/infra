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

# htpasswd file for basic auth (dawnfire/registry-htpasswd, key htpasswd),
# made with `htpasswd -nbB <user> '<password>'`; bcrypt is the only hash
# the registry accepts. It's a SealedSecret owned by Flux
# (infrastructure/adopted-secrets/), adopted from this module on Dec 15 2026.
locals {
  htpasswd_secret_name = "registry-htpasswd"

  # Frees the space of images that were removed (infrastructure/app-builds,
  # tidy-images). It runs before the registry opens, because a push that lands
  # during the sweep could lose layers.
  #
  # It sweeps only when tidy-images has asked, by writing the time into the pod
  # template's dawnfire.casa/clean-up annotation, and once per ask. Any other
  # restart goes straight through. It never fails: a registry with too much in
  # it is better than none. What happened goes in the termination message, which
  # tidy-images reads.
  clean_up_script = <<-EOT
    done=/var/lib/registry/last-clean-up
    say() { echo "$1" | tee /dev/termination-log; }
    size() { du -sm /var/lib/registry | cut -f1; }

    if [ -z "$ASKED" ] || [ "$ASKED" = "$(cat $done 2>/dev/null)" ]; then
      say "no sweep asked for"
      exit 0
    fi
    # Written first, so that a sweep that goes wrong isn't repeated at every start.
    echo "$ASKED" > $done || { say "failed: can't write to the volume"; exit 0; }

    before=$(size)
    if timeout 600 registry garbage-collect --delete-untagged \
      /etc/distribution/config.yml > /tmp/sweep.log 2>&1; then
      grep eligible /tmp/sweep.log
      say "swept: $before MB before, $(size) MB after"
    else
      tail -n 20 /tmp/sweep.log
      say "failed: $(tail -n 1 /tmp/sweep.log)"
    fi
    exit 0
  EOT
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
    # The registry reads htpasswd only at startup. Reloader restarts it when the
    # Secret changes (this replaced a checksum/htpasswd pod-template annotation
    # computed from the Terraform variable).
    annotations = {
      "secret.reloader.stakater.com/reload" = local.htpasswd_secret_name
    }
  }

  spec {
    replicas = 1

    # The old pod has to be gone before the new one sweeps.
    strategy {
      type = "Recreate"
    }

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
      }

      spec {
        init_container {
          name = "clean-up"
          # Version 3 on purpose, and the same as below. In 2.8.3, the sweep
          # deletes parts of every image that buildx pushes, tagged or not.
          image   = "registry:3.1.5"
          command = ["sh", "-c", local.clean_up_script]

          env {
            name  = "REGISTRY_STORAGE_FILESYSTEM_ROOTDIRECTORY"
            value = "/var/lib/registry"
          }

          env {
            name = "ASKED"
            value_from {
              field_ref {
                field_path = "metadata.annotations['dawnfire.casa/clean-up']"
              }
            }
          }

          volume_mount {
            name       = "registry-data"
            mount_path = "/var/lib/registry"
          }
        }

        container {
          name  = "registry"
          image = "registry:3.1.5"

          env {
            name  = "REGISTRY_STORAGE_FILESYSTEM_ROOTDIRECTORY"
            value = "/var/lib/registry"
          }

          # Lets tidy-images remove tags. So can anyone else with the login.
          env {
            name  = "REGISTRY_STORAGE_DELETE_ENABLED"
            value = "true"
          }

          # The image's own config says debug.
          env {
            name  = "REGISTRY_LOG_LEVEL"
            value = "info"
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
            secret_name = local.htpasswd_secret_name
          }
        }
      }
    }
  }

  # Reloader (annotations strategy) and tidy-images restart the pod by writing
  # these annotations on the pod template. Without the ignore, every plan after
  # that would show drift and the next apply would roll the pod again.
  lifecycle {
    ignore_changes = [
      spec[0].template[0].metadata[0].annotations["reloader.stakater.com/last-reloaded-from"],
      spec[0].template[0].metadata[0].annotations["dawnfire.casa/clean-up"],
    ]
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
