resource "helm_release" "longhorn" {
  name             = "longhorn"
  repository       = "https://charts.longhorn.io"
  chart            = "longhorn"
  version          = var.chart_version
  namespace        = var.namespace
  create_namespace = true

  # Wait for all Longhorn pods to be ready before Terraform considers this done.
  # Required: storage-classes/ module depends on Longhorn CRDs existing.
  wait    = true
  timeout = 600 # Longhorn takes a while on first install (image pulls + CRD registration)

  set = [{
    name  = "defaultSettings.defaultReplicaCount"
    value = var.replica_count
  },
  {
    name  = "defaultSettings.storageOverProvisioningPercentage"
    value = var.storage_over_provisioning_percentage
  }, 
  {
    name  = "defaultSettings.storageMinimalAvailablePercentage"
    value = var.storage_minimal_available_percentage
  },

  # Where Longhorn puts the default disk on a node. Only read when a node
  # first registers with Longhorn; existing nodes keep the disks they have
  # (see README, "Data path").
  {
    name  = "defaultSettings.defaultDataPath"
    value = var.default_data_path
  },

  # Longhorn's disk is opt-in (Dec 21, 2026 storage plan): a newly registered
  # node gets a default disk only if it carries the label
  # node.longhorn.io/create-default-disk=true. No node does on purpose:
  # Babbage already has its disk, Turing's (/mnt/media/longhorn) is added
  # explicitly after it joins, and laptops get none. Apply this before any
  # laptop joins k3s (see README, "Which nodes hold Longhorn data").
  {
    name  = "defaultSettings.createDefaultDiskLabeledNodes"
    value = tostring(var.create_default_disk_labeled_nodes)
  },

  # The chart's own Ingress stays off. The UI's Ingress lives in Flux, in
  # infrastructure/longhorn-ui/, and its login in apps/tinyauth. This only
  # turns off the chart's Ingress; the longhorn-frontend Service is still
  # created and is what that Ingress points at.
  {
    name  = "ingress.enabled"
    value = "false"
  }]

  # Nested values, which are easier to read here than as set entries.
  values = [yamlencode({
    persistence = {
      # The chart marks its own "longhorn" class (3 replicas) as the cluster
      # default. longhorn-bulk is the default (02-storage-classes), so turn
      # this off. Longhorn applies it by deleting and recreating the "longhorn"
      # StorageClass; volumes that already exist aren't touched.
      defaultClass = false
    }

    # Since 1.12.1 the chart ships internal NetworkPolicies
    # (networkPolicies.restrictInternalTraffic, default true), and k3s enforces
    # them, so only Longhorn's own pods can reach longhorn-manager. Port 9500
    # serves both the metrics and Longhorn's API, so let in the Prometheus pods
    # and nothing else. One entry with both selectors means "and"; two entries
    # would mean "or". The scrape itself is set up in 08-prometheus-grafana.
    networkPolicies = {
      metricsScrapeSources = [{
        namespaceSelector = {
          matchLabels = { "kubernetes.io/metadata.name" = "monitoring" }
        }
        podSelector = {
          matchLabels = { "app.kubernetes.io/name" = "prometheus" }
        }
      }]
    }
  })]

  # Node-level prerequisites (open-iscsi, nfs-client) are Ansible's job (layer1-base).
  # If those aren't present, Longhorn manager pods will fail to start — check node logs.
}
