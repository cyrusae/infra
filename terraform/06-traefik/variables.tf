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
  # 43.x runs Traefik Proxy v3.8. Helm does not upgrade CRDs: apply the
  # chart's CRDs before every major bump (see terraform/UPGRADES.md).
  description = "Traefik Helm chart version."
  type        = string
  # renovate: datasource=helm depName=traefik registryUrl=https://traefik.github.io/charts
  default     = "43.3.0"
}

variable "namespace" {
  description = "Namespace to deploy Traefik into."
  type        = string
  default     = "traefik"
}

variable "load_balancer_ip" {
  description = "Static IP for the Traefik LoadBalancer service. Must be within the MetalLB pool."
  type        = string
  default     = "192.168.4.240"
}
