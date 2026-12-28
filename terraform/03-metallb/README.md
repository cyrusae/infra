# metallb

Deploys MetalLB in L2 mode via Helm, and configures the IP address pool for LoadBalancer services.

**Apply order:** Layer 3, step 3. After `../01-longhorn/` and `../02-storage-classes/`.  
**Depends on:** A healthy K3s cluster with k3s's own ServiceLB disabled (the Ansible k3s config templates do that). Longhorn not strictly required, but apply order is conventional.

---

## IP Allocation

MetalLB pool: `192.168.4.240–192.168.4.254` (15 addresses)  
Eero DHCP pool ends at: `192.168.4.239` — no overlap.

Planned assignments (each service asks for its own, not here: Traefik through `spec.loadBalancerIP`, Pi-hole through the `metallb.io/loadBalancerIPs` annotation):

| IP | Service |
| ---- | --------- |
| `192.168.4.240` | Traefik (ingress entrypoint) |
| `192.168.4.241` | Pi-hole (DNS on port 53) |
| `192.168.4.242+` | Available |

---

## Apply

```bash
terraform init -backend-config=../backend.hcl   # first time in a fresh clone; copy ../backend.hcl.example
```

**First install only:** this module creates custom resources whose definitions come from its own chart, so install the chart first:

```bash
terraform apply -target=helm_release.metallb
```

Then, and every time after:

```bash
terraform plan
terraform apply
```

Verify pool and advertisement were created:

```bash
kubectl get ipaddresspool -n metallb-system
kubectl get l2advertisement -n metallb-system
```

Verify speakers are healthy (one per node):

```bash
kubectl get pods -n metallb-system
```

---

## Ghost State Warning

The Feb 2026 rebuild was triggered in part by corrupted MetalLB memberlist gossip state that made all three speakers of the cluster at the time think each other had failed. This is unrecoverable without a full reinstall. On a clean cluster this won't happen, but if MetalLB speakers start behaving erratically after a network partition or node failure, the fastest fix is:

```bash
# In terraform/03-metallb
terraform destroy
terraform apply -target=helm_release.metallb
terraform apply
```

MetalLB holds no persistent state, so nothing is lost. But Traefik and Pi-hole have no LAN address in between, so every `*.dawnfire.casa` site and the house's primary DNS are down until the last step finishes.

---

## Variables

| Variable | Default | Description |
| ---------- | --------- | ------------- |
| `chart_version` | `0.15.3` | MetalLB Helm chart version |
| `namespace` | `metallb-system` | Deployment namespace |
| `ip_pool_range` | `192.168.4.240-192.168.4.254` | LoadBalancer IP pool |
| `ip_pool_name` | `default-pool` | IPAddressPool resource name |
| `kubeconfig_path` | `~/.kube/config` | Path to kubeconfig |
| `kubeconfig_context` | `""` | kubeconfig context (empty = current) |
