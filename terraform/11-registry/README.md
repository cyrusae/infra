# registry

Deploys a private Docker registry at `registry.dawnfire.casa`.

**Apply order:** Layer 5, step 2. After `../10-pihole/`.  
**Namespace:** `dawnfire` — shared with Homepage and other household services.

---

## Usage

```bash
# Push an image
docker tag myimage registry.dawnfire.casa/myimage:latest
docker push registry.dawnfire.casa/myimage:latest

# Pull in a K8s manifest
image: registry.dawnfire.casa/myimage:latest

# List images in registry (from any machine with DNS working)
curl -u dawnfire https://registry.dawnfire.casa/v2/_catalog
```

K3s nodes resolve with 1.1.1.1 and need the login, so `ansible/roles/k3s_registry` (in `site-k3s.yml`, tag `k3s_registry`) adds an `/etc/hosts` entry pointing the name at Traefik and writes `/etc/rancher/k3s/registries.yaml`. No mirror entry is needed: Traefik serves a valid Let's Encrypt cert.

---

## Storage

Uses `longhorn-bulk` (single replica) — images can be rebuilt from source if lost. Upgrade to `longhorn-duplicate` if you accumulate slow-to-rebuild images.

Old images are removed weekly by `tidy-images` (`infrastructure/app-builds/README.md`, "Cleaning up old images"). It asks for the space back by writing a `dawnfire.casa/clean-up` annotation on this Deployment. That restarts the pod, and the `clean-up` init container sweeps the volume before the registry opens. Any other restart, this module's applies included, doesn't sweep. To see what the last start did:

```bash
kubectl -n dawnfire logs deploy/registry -c clean-up
```

This needs registry version 3. In 2.8.3, the same sweep deletes parts of every image that buildx pushes.

Default size: 20Gi. Expand by updating `storage_size` and running `terraform apply` — Longhorn supports online expansion.

---

## Auth

Basic auth from an htpasswd file (Secret `registry-htpasswd`). Make the line with bcrypt, which is the only hash the registry accepts:

```bash
htpasswd -nbB dawnfire '<password>'      # macOS has htpasswd built in
```

The Secret is a SealedSecret applied by Flux from `infrastructure/adopted-secrets/`. To change the login, put the new line in `TF_VAR_registry_htpasswd` in `secrets.env` (in single quotes, so the `$`s survive) and run `terraform/seal-secrets.sh`. Terraform itself no longer reads that variable. Reloader restarts the registry when the Secret changes, because the registry reads htpasswd only at startup.

The same username and password go to:

- `docker login registry.dawnfire.casa` on each machine that pushes (buildx forwards it to the BuildKit pod).
- `vault_registry_password` in `ansible/group_vars/all/vault.yml` (username: `k3s_registry_username`), which `roles/k3s_registry` writes into each node's `registries.yaml`.

Turning auth on breaks anonymous pulls, so run the `k3s_registry` play before applying this. Still reachable only from the LAN and Tailscale; don't expose it publicly without more than basic auth.

---

## Homepage Discovery

This module includes `gethomepage.dev/` annotations on the Ingress. When Homepage is deployed with cluster RBAC (see `../12-homepage/`), the registry tile appears automatically under the "Infrastructure" group.

---

## Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `namespace` | `dawnfire` | Deployment namespace |
| `storage_class` | `longhorn-bulk` | Storage class for registry PVC |
| `storage_size` | `20Gi` | Registry PVC size |
| `hostname` | `registry.dawnfire.casa` | Ingress hostname |
| `cert_issuer` | `letsencrypt-prod` | cert-manager ClusterIssuer |
| `kubeconfig_path` | `~/.kube/config` | Path to kubeconfig |
| `kubeconfig_context` | `""` | kubeconfig context (empty = current) |
