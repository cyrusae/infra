###############################################################################
# terraform/sealed-secrets/variables.tf
###############################################################################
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
  type        = string
  description = "Helm chart version for sealed-secrets. Pin this and update deliberately."
  # 2.22.0 = controller v0.41.2 (fixes the /v1/verify and /v1/rotate
  # decryption-oracle issues from v0.39.0/v0.40.0).
  # renovate: datasource=helm depName=sealed-secrets registryUrl=https://bitnami.github.io/sealed-secrets
  default     = "2.22.0"
}
