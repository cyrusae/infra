# terraform/sealed-secrets

Deploys the Bitnami Sealed Secrets controller into `kube-system`.

## What this does

Installs the controller that watches for `SealedSecret` custom resources and decrypts them into plain `kubernetes_secret` objects in-cluster. Encrypted SealedSecret YAMLs are safe to commit to git.

## Layer placement

Layer 3 — apply after MetalLB, before any service modules that depend on
SealedSecrets.

## Critical: back up the master key

The controller generates a private key on first install, and by default adds a
new one every 30 days (old keys are kept, so older SealedSecrets keep working).
Each key is a Secret in `kube-system` named `sealed-secrets-key<suffix>`, labelled
`sealedsecrets.bitnami.com/sealed-secrets-key`. Back up **all** of them.

**Back these up to Bitwarden before sealing anything you care about:**

```bash
kubectl get secret -n kube-system \
  -l sealedsecrets.bitnami.com/sealed-secrets-key \
  -o yaml > sealed-secrets-master-key.yaml
```

Store `sealed-secrets-master-key.yaml` in Bitwarden as an attachment. It is
too long for a secure note (Bitwarden caps notes at 10,000 encrypted characters).
The full procedure, including how to test the backup offline, is the Notion runbook
"SealedSecrets: setup, key backup and restore" (Homelab > Runbooks).

## Rebuilding with an existing key

To preserve SealedSecrets across a cluster rebuild:

```bash
# On new cluster, before applying this module:
kubectl apply -f sealed-secrets-master-key.yaml

# Now apply the module — controller picks up the existing key
terraform apply
```

If you apply the module first, it generates a new key and all existing
SealedSecrets become unrecoverable.

## Creating SealedSecrets (on Astraeus)

Install kubeseal:

```bash
# Arch Linux
paru -S kubeseal  # or download binary from GitHub releases

# Fetch the public key (one-time, or after key rotation)
kubeseal --fetch-cert \
  --controller-name=sealed-secrets-controller \
  --controller-namespace=kube-system \
  > pub-cert.pem
```

Seal a secret:

```bash
# Create the plain Secret manifest (never commit this)
kubectl create secret generic my-secret \
  --namespace=my-namespace \
  --from-literal=password=supersecret \
  --dry-run=client -o yaml > plain-secret.yaml

# Seal it (safe to commit)
kubeseal --format=yaml --cert=pub-cert.pem < plain-secret.yaml > sealed-secret.yaml

# Apply to cluster
kubectl apply -f sealed-secret.yaml
```

## Moving to Flux

Flux manifests for this controller are in `infrastructure/sealed-secrets/`, wired up
by `clusters/babbage/sealed-secrets.yaml` with `suspend: true`. They adopt this same
Helm release (same name, namespace, chart version and values). The order:

1. Back up and test the keys.
2. `terraform state rm helm_release.sealed_secrets` in this module.
3. Set `suspend: false`, push, and check `helm history sealed-secrets -n kube-system`.

After that, don't apply or destroy this module.

Once Flux owns the release, its HelmRelease turns key renewal off
(`keyrenewperiod: "0"`), so from then on there is one key to back up, not one
per month. That change ships separately from the adoption, so a failed adoption
has only one cause.

## Inputs

| Name | Type | Default | Description |
|------|------|---------|-------------|
| `chart_version` | string | `"2.18.1"` | Helm chart version |

## Outputs

| Name | Description |
|------|-------------|
| `controller_name` | Controller deployment name in kube-system |
| `chart_version` | Deployed chart version |
