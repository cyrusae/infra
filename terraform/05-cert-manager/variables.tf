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
  # Upgrade one minor at a time: v1.19.x -> v1.20.5 -> v1.21.x -> v1.22.0.
  # Apply each step in between with -var chart_version=... first (see
  # terraform/UPGRADES.md). v1.22 supports Kubernetes 1.34 to 1.38; v1.21
  # stops at 1.36, so this comes before k3s 1.37.
  description = "cert-manager Helm chart version."
  type        = string
  # renovate: datasource=helm depName=cert-manager registryUrl=https://charts.jetstack.io
  default     = "v1.22.0"
}

variable "namespace" {
  description = "Namespace to deploy cert-manager into."
  type        = string
  default     = "cert-manager"
}

variable "acme_email" {
  description = "Email address for Let's Encrypt ACME account registration."
  type        = string
  default     = "cyrus@dawnfire.casa"
}
