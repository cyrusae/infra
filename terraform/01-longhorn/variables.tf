variable "kubeconfig_path" {
  description = "Path to kubeconfig file."
  type        = string
  default     = "~/.kube/config"
}

variable "kubeconfig_context" {
  description = "kubeconfig context to use. Leave empty to use the current context."
  type        = string
  default     = ""
}

variable "chart_version" {
  # Longhorn only upgrades one minor at a time and refuses to skip:
  # 1.11.x -> 1.12.2 -> 1.13.0. Apply the intermediate step with
  # -var chart_version=1.12.2 first (see terraform/UPGRADES.md).
  # 1.13 needs Kubernetes 1.34+, so upgrade k3s first.
  description = "Longhorn Helm chart version."
  type        = string
  # renovate: datasource=helm depName=longhorn registryUrl=https://charts.longhorn.io
  default     = "1.13.1"
}

variable "namespace" {
  description = "Namespace to deploy Longhorn into."
  type        = string
  default     = "longhorn-system"
}

variable "replica_count" {
  description = "Default number of Longhorn volume replicas (used for the Longhorn default storage class, not our custom tiers)."
  type        = number
  default     = 3
}

variable "storage_over_provisioning_percentage" {
  description = "Longhorn storage over-provisioning percentage."
  type        = number
  default     = 200
}

variable "storage_minimal_available_percentage" {
  description = "Longhorn will refuse to schedule replicas if available disk space drops below this percentage."
  type        = number
  default     = 10
}

variable "default_data_path" {
  # Must be on the node's big drive, not the OS disk. Ansible's storage role
  # mounts that drive at /mnt/storage. Longhorn only uses this for a node's
  # first default disk, when the node registers with Longhorn.
  description = "Host path for the default Longhorn disk on newly registered nodes."
  type        = string
  default     = "/mnt/storage/longhorn"
}

variable "create_default_disk_labeled_nodes" {
  # true: only nodes labelled node.longhorn.io/create-default-disk=true get a
  # default disk when they first register. Existing disks (Babbage's) are
  # untouched either way. See README, "Which nodes hold Longhorn data".
  description = "Create a default Longhorn disk only on nodes labelled for it."
  type        = bool
  default     = true
}
