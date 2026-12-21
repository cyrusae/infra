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

  # The chart's own Ingress stays off. The UI's Ingress, its basic-auth
  # Middleware and the sealed password live together in Flux, in
  # infrastructure/longhorn-ui/. This only turns off the chart's Ingress;
  # the longhorn-frontend Service is still created and is what that Ingress
  # points at.
  {
    name  = "ingress.enabled"
    value = "false"
  }]

  # Since 1.12.1 the chart ships internal NetworkPolicies
  # (networkPolicies.restrictInternalTraffic, default true). k3s enforces
  # NetworkPolicy, and K3s + Flannel is on Longhorn's validated list. If
  # Prometheus ever scrapes longhorn-manager on :9500, add a scoped
  # NetworkPolicy for it: see Longhorn's allow-prometheus-to-longhorn-manager
  # example.

  # Node-level prerequisites (open-iscsi, nfs-client) are Ansible's job (layer1-base).
  # If those aren't present, Longhorn manager pods will fail to start — check node logs.
}
