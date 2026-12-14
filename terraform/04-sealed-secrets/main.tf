# -----------------------------------------------------------------------------
# Sealed Secrets Controller
#
# Decrypts SealedSecret CRs into plain Secrets in-cluster.
# The controller's private keys are Secrets in kube-system named
# sealed-secrets-key<suffix>, all labelled sealedsecrets.bitnami.com/sealed-secrets-key.
# A new one is added every 30 days by default, so there can be several: back up
# ALL of them (the label selector below does), and test the backup.
#
#   kubectl get secret -n kube-system -l sealedsecrets.bitnami.com/sealed-secrets-key \
#     -o yaml > sealed-secrets-master-key.yaml
#
# On rebuild, restore them BEFORE the controller starts:
#
#   kubectl apply -f sealed-secrets-master-key.yaml
#
# Without the backup, all SealedSecrets become unrecoverable on cluster destroy.
#
# MOVING TO FLUX: infrastructure/sealed-secrets + clusters/babbage/sealed-secrets.yaml
# (suspended). Once Flux owns the release, run `terraform state rm
# helm_release.sealed_secrets` here and never apply or destroy this module again.
# Runbook: Notion > Homelab > Runbooks > "SealedSecrets: setup, key backup and restore".
# -----------------------------------------------------------------------------

resource "helm_release" "sealed_secrets" {
  name             = "sealed-secrets"
  repository       = "https://bitnami-labs.github.io/sealed-secrets"
  chart            = "sealed-secrets"
  version          = var.chart_version
  namespace        = "kube-system"
  atomic           = true
  cleanup_on_fail  = true
  timeout          = 120

  # Controller manages its own key rotation; don't override defaults.
  # Key renewal period defaults to 30 days; keys are added not replaced,
  # so old SealedSecrets continue to work after rotation.
  set = [{
    name  = "fullnameOverride"
    value = "sealed-secrets-controller"
  }]
}
