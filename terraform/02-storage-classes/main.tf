# Storage class definitions for the dawnfire.casa cluster.
#
# Tier summary:
#   longhorn-critical  — 3 replicas, one per node. For etcd, certs, anything that must survive node loss.
#   longhorn-duplicate — 2 replicas, best-effort placement. For important-but-recoverable data (Pi-hole, registry).
#   longhorn-bulk      — 1 replica, most space available. For large/cheap data (media, downloads).
#   longhorn-sticky    — 1 replica, WaitForFirstConsumer. Pod and volume land on the same node and stay together.
#
# Apply AFTER longhorn/ — Longhorn CRDs must exist for these resources to register.
# Changing numberOfReplicas or dataLocality requires deleting and recreating the StorageClass (immutable fields).
# PVCs are NOT affected by StorageClass changes — existing volumes keep their current configuration.

resource "kubernetes_storage_class_v1" "longhorn_critical" {
  metadata {
    name = "longhorn-critical"
    annotations = {
      # Not the cluster default; longhorn-bulk is (see below).
      "storageclass.kubernetes.io/is-default-class" = "false"
    }
  }

  storage_provisioner    = "driver.longhorn.io"
  reclaim_policy         = "Delete"
  volume_binding_mode    = "Immediate"
  allow_volume_expansion = true

  parameters = {
    numberOfReplicas    = tostring(var.replicas_critical)
    dataLocality        = "best-effort"
    fromBackup          = ""
    fsType              = "ext4"
  }
}

resource "kubernetes_storage_class_v1" "longhorn_duplicate" {
  metadata {
    name = "longhorn-duplicate"
    annotations = {
      "storageclass.kubernetes.io/is-default-class" = "false"
    }
  }

  storage_provisioner    = "driver.longhorn.io"
  reclaim_policy         = "Delete"
  volume_binding_mode    = "Immediate"
  allow_volume_expansion = true

  parameters = {
    numberOfReplicas    = tostring(var.replicas_duplicate)
    dataLocality        = "disabled"
    fromBackup          = ""
    fsType              = "ext4"
  }
}

resource "kubernetes_storage_class_v1" "longhorn_bulk" {
  metadata {
    name = "longhorn-bulk"
    annotations = {
      # The cluster default since Dec 2026, so a PVC or chart that names no
      # class gets an ordinary Longhorn volume. Before, k3s's own local-path
      # was the default and put such volumes on Babbage's 120 GB OS SSD. k3s
      # re-applied that default on every restart, so this only sticks with
      # k3s's local-storage disabled (Ansible k3s config templates) and
      # local-path run by Flux instead (infrastructure/local-path/, not the
      # default). Safe to apply before k3s's copy is gone: with two defaults
      # Kubernetes uses the newer class, and this one is newer. Apply it before
      # 01-longhorn turns off the chart's own default, though; see README.
      "storageclass.kubernetes.io/is-default-class" = "true"
    }
  }

  storage_provisioner    = "driver.longhorn.io"
  reclaim_policy         = "Delete"
  volume_binding_mode    = "Immediate"
  allow_volume_expansion = true

  parameters = {
    numberOfReplicas    = tostring(var.replicas_bulk)
    dataLocality        = "disabled"
    fromBackup          = ""
    fsType              = "ext4"
  }
}

resource "kubernetes_storage_class_v1" "longhorn_sticky" {
  metadata {
    name = "longhorn-sticky"
    annotations = {
      "storageclass.kubernetes.io/is-default-class" = "false"
    }
  }

  storage_provisioner    = "driver.longhorn.io"
  reclaim_policy         = "Delete"
  volume_binding_mode    = "WaitForFirstConsumer" # Must be WaitForFirstConsumer for strict-local to work
  allow_volume_expansion = true

  parameters = {
    numberOfReplicas    = "1"
    dataLocality        = "strict-local" # Volume lives on whichever node the pod lands on
    fromBackup          = ""
    fsType              = "ext4"
  }
}
