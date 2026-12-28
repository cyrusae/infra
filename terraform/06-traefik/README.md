# traefik

Deploys Traefik as the cluster ingress controller via Helm.

**Apply order:** Layer 3, step 5 (final layer 3 step). After `../05-cert-manager/`.  
**Depends on:** MetalLB (for LoadBalancer IP) and cert-manager (ClusterIssuers must exist before certs can issue).

---

## K3s Built-in Traefik

K3s ships with its own Traefik instance. We manage Traefik ourselves for version control and configuration ownership. The Ansible templates for `/etc/rancher/k3s/config.yaml` (`roles/k3s_primary` and `roles/k3s_secondary`) **disable the K3s built-in**:

```yaml
disable:
  - traefik
```

Without that line, two Traefik instances will compete for port 80/443 and you'll get phantom port conflicts.

---

## Architecture

Traefik gets `192.168.4.240` (first MetalLB IP) as a stable LoadBalancer IP. All `*.dawnfire.casa` wildcard DNS points here. Pi-hole serves DNS on `192.168.4.241:53` with a custom entry: `*.dawnfire.casa → 192.168.4.240`.

Port layout:

- `:80` — HTTP, redirects to HTTPS for every site, set on the entry point itself (`ports.web.http.redirections` in `main.tf`)
- `:443` — HTTPS, TLS terminated by Traefik using cert-manager certificates

---

## Apply

```bash
terraform init -backend-config=../backend.hcl   # first time in a fresh clone; copy ../backend.hcl.example
terraform plan
terraform apply
```

Verify Traefik has its LoadBalancer IP:

```bash
kubectl get svc -n traefik
# EXTERNAL-IP should be 192.168.4.240
```

---

## The Redirect Middleware

This module also creates a `redirect-to-https` Middleware in the `traefik` namespace. A new Ingress doesn't need it, because the entry point already redirects. Several existing ones still reference it, so don't remove it:

```yaml
annotations:
  traefik.ingress.kubernetes.io/router.middlewares: "traefik-redirect-to-https@kubernetescrd"
```

---

## Variables

| Variable | Default | Description |
| ---------- | --------- | ------------- |
| `chart_version` | `43.3.0` | Traefik Helm chart version (Traefik Proxy v3.8). Apply CRDs first when bumping a major; see `terraform/UPGRADES.md` |
| `namespace` | `traefik` | Deployment namespace |
| `load_balancer_ip` | `192.168.4.240` | Static IP from MetalLB pool |
| `kubeconfig_path` | `~/.kube/config` | Path to kubeconfig |
| `kubeconfig_context` | `""` | kubeconfig context (empty = current) |
