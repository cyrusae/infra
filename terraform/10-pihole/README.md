# pihole

Deploys Pi-hole for network-wide DNS and ad blocking.

**Apply order:** Layer 5, step 1. After all Layer 3 (core) and Layer 4 (monitoring) modules.

---

## Architecture

The pre-rebuild cluster had Pi-hole using a LoadBalancer on ports 80, 443, and 53 — which conflicted with Traefik's ports and caused phantom port reservations. This is fixed:

- **DNS:** LoadBalancer on port 53 only, IP `192.168.4.241`
- **Web UI:** ClusterIP service + Traefik Ingress at `https://pihole.dawnfire.casa/admin`
- No host ports. No conflict with Traefik.

**If it goes down:** it's one pod with one copy of its data (`longhorn-bulk`), so it's only as available as the node holding that copy. Devices fall back to the secondary DNS (1.1.1.1), which knows the internet but not `*.dawnfire.casa`.

---

## Apply

The admin password lives in Secret `pihole/pihole-password`, a SealedSecret applied by Flux from `infrastructure/adopted-secrets/`. On a first install the pod waits for that Secret. Reloader restarts Pi-hole when it changes. To rotate it, see that directory's README.

```bash
terraform init -backend-config=../backend.hcl   # first time in a fresh clone; copy ../backend.hcl.example
terraform plan
terraform apply
```

---

## After Apply — DNS Cutover

Verify Pi-hole is serving DNS before switching Eero:

```bash
# From any machine on the network
nslookup pihole.dawnfire.casa 192.168.4.241
# Should return 192.168.4.240 (Traefik IP)

nslookup google.com 192.168.4.241
# Should return a real IP
```

Then in Eero app: Network Settings → DNS → Custom:

- Primary: `192.168.4.241`
- Secondary: `1.1.1.1`

Also disable **Eero Secure** and **Eero DNS Caching** — both bypass Pi-hole.

---

## Custom DNS

Pi-hole resolves `*.dawnfire.casa` → `192.168.4.240` (Traefik) via a dnsmasq config mounted from a ConfigMap. If Traefik's IP ever changes, update the `traefik_ip` variable, re-apply, and restart the pod (`kubectl -n pihole rollout restart deploy/pihole`): a running pod doesn't see the change.

**On a fresh volume, check that this works.** Pi-hole v6 ignores `/etc/dnsmasq.d` unless its `misc.etc_dnsmasq_d` setting is on, and this module doesn't turn it on. If the first `nslookup` above returns nothing, turn it on in the web UI under Settings > All settings > Miscellaneous. The setting is saved on the config volume.

---

## Variables

| Variable | Default | Description |
| ---------- | --------- | ------------- |
| `namespace` | `pihole` | Deployment namespace |
| `upstream_dns_1` | `1.1.1.1` | Primary upstream DNS |
| `upstream_dns_2` | `8.8.8.8` | Secondary upstream DNS |
| `timezone` | `America/New_York` | Container timezone |
| `load_balancer_ip` | `192.168.4.241` | DNS LoadBalancer IP (MetalLB pool) |
| `traefik_ip` | `192.168.4.240` | Traefik IP — used in wildcard DNS entry |
| `storage_class` | `longhorn-bulk` | Storage class for PVCs |
| `config_storage_size` | `1Gi` | Config PVC size |
| `dnsmasq_storage_size` | `500Mi` | dnsmasq PVC size |
| `cert_issuer` | `letsencrypt-prod` | cert-manager ClusterIssuer |
| `kubeconfig_path` | `~/.kube/config` | Path to kubeconfig |
| `kubeconfig_context` | `""` | kubeconfig context (empty = current) |
