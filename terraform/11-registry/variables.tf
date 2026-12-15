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

variable "namespace" {
  description = "Namespace to deploy the registry into."
  type        = string
  default     = "dawnfire"
}

variable "storage_class" {
  description = "Storage class for registry PVC."
  type        = string
  default     = "longhorn-bulk"
}

variable "storage_size" {
  description = "Registry PVC size. Images compress well but build up over time."
  type        = string
  default     = "20Gi"
}

variable "cert_issuer" {
  description = "cert-manager ClusterIssuer for the registry Ingress."
  type        = string
  default     = "letsencrypt-prod"
}

variable "hostname" {
  description = "Hostname for the registry Ingress."
  type        = string
  default     = "registry.dawnfire.casa"
}

variable "registry_htpasswd" {
  description = "htpasswd line(s) for registry basic auth, from `htpasswd -nbB <user> '<password>'`. Set via TF_VAR_registry_htpasswd (secrets.env)."
  type        = string
  sensitive   = true
}
