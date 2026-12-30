# Chart upgrades, December 2026

Order matters. Run these after the boot-day checklist's k3s step, so the
cluster is on Kubernetes 1.35 (Longhorn 1.13 needs 1.34+). Take an etcd
snapshot before you start: `sudo k3s etcd-snapshot save`.

Check what is installed first, since the module defaults now point at the
targets:

```bash
helm list -A
```

Every step below is a `terraform apply` in the module's directory. Read the
plan before you say yes: it should only change the chart version (and, for
Traefik, the two values noted below).

## 1. sealed-secrets 2.18.1 -> 2.22.0

Back up the sealing key first. Without it, every SealedSecret is lost if
the cluster is rebuilt:

```bash
kubectl get secret -n kube-system -l sealedsecrets.bitnami.com/sealed-secrets-key \
  -o yaml > sealed-secrets-master-key.yaml   # then into Bitwarden, not git
```

Then `terraform apply` in `04-sealed-secrets`. Update `kubeseal` on
Astraeus to v0.41.x to match.

Since v0.41.0 the controller puts back a Secret that someone edited by
hand. Change the SealedSecret instead.

## 2. cert-manager v1.19.x -> v1.20.5 -> v1.21.3

cert-manager supports one minor version at a time.

```bash
cd terraform/05-cert-manager
terraform apply -var chart_version=v1.20.5
kubectl get certificates -A          # all READY=True before going on
terraform apply -var chart_version=v1.21.4   # then step 5 for 1.22
kubectl get certificates -A
```

The breaking changes in 1.20 and 1.21 are RBAC and Prometheus values that
this module doesn't use. `crds.enabled=true` means the chart upgrades the
cert-manager CRDs itself.

## 3. Longhorn 1.11.x -> 1.12.2 -> 1.13.0

Longhorn refuses to skip a minor version. Before each step:

- In the Longhorn UI, every volume should be Healthy. Don't upgrade with a
  Faulted volume: its unusable replicas can be deleted.
- Take a Longhorn system backup if a backup target is set.

```bash
cd terraform/01-longhorn
terraform apply -var chart_version=1.12.2
kubectl -n longhorn-system get pods   # all Running, then check the UI
terraform apply                       # default is 1.13.0
```

From 1.12.1 Longhorn adds internal NetworkPolicies, and k3s enforces them.
K3s with Flannel is on Longhorn's tested list, so nothing should break. If
a volume gets stuck attaching after the upgrade, look at those policies
first (`kubectl -n longhorn-system get networkpolicy`).

Existing volumes keep the old engine image after each step, because
Longhorn's automatic engine upgrade is off by default (its per-node limit
is 0). Upgrade the volumes' engines from the UI (Volume > Upgrade Engine)
after 1.12.2 and again after 1.13.0, before moving on.

## 4. Traefik chart 39.0.6 -> 43.3.0 (Traefik Proxy v3.6 -> v3.8)

Helm never upgrades CRDs, so apply the new ones first:

```bash
helm repo add traefik https://traefik.github.io/charts && helm repo update
helm show crds traefik/traefik --version 43.3.0 \
  | kubectl apply --server-side --force-conflicts -f -
cd terraform/06-traefik
terraform apply
```

What changed in this module's values:

- `service.type` became `service.spec.type`. Chart 40 stopped reading the
  old key and chart 43 rejects it.
- `global.aliasHeadersStrategy=delete` is new. It drops request headers
  whose names alias another header once PHP sees them (`X_Auth_User` and
  `X-Auth-User` both become `HTTP_X_AUTH_USER`). Nextcloud is PHP, so this
  closes a header-spoofing path. Traefik also logs a warning at startup for
  each entry point without it.

The other breaking changes between 39 and 43 (log keys renamed, file
provider content, Kubernetes 1.30+, Gateway API) don't touch this module.

Afterwards check the dashboards and Nextcloud load through
`*.dawnfire.casa`, and that `kubectl -n traefik logs deploy/traefik` has no
errors about unknown fields.

## 5. cert-manager v1.21.x -> v1.22.0 (before k3s 1.37)

cert-manager 1.21 supports Kubernetes up to 1.36; 1.22 covers 1.34 to 1.38.
From any 1.21 patch it's one apply:

```bash
cd terraform/05-cert-manager
terraform init -backend-config=../backend.hcl
terraform plan                       # only the cert-manager release's version
terraform apply
kubectl get clusterissuer            # both READY=True
kubectl get certificates -A          # all READY=True
```

The upgrade doesn't reissue our certificates. The breaking changes in 1.22
are about ECDSA keys, stricter checks on hand-written Certificates, HTTP-01
solver images and wildcard CNAMEs. We use none of those: every certificate
comes from an Ingress, with the default RSA key, one hostname and DNS-01.

To go back: `terraform apply -var chart_version=v1.21.4`.
