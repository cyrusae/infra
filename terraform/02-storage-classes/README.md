# storage-classes

Defines the four Longhorn storage tiers for the dawnfire.casa cluster.

**Apply order:** Layer 3, step 2. Apply after `../01-longhorn/` — Longhorn CRDs must exist first.

---

## Tiers

| Class | Replicas | Binding | Data Locality | Use For |
| ------- | ---------- | --------- | --------------- | --------- |
| `longhorn-critical` | 3 (one/node) | Immediate | best-effort | Anything that must survive node loss. Only the torn-down Nextcloud module asks for it |
| `longhorn-duplicate` | 2 | Immediate | disabled | Important but recoverable: Grafana and Prometheus |
| `longhorn-bulk` | 1 | Immediate | disabled | Most things: app data, databases, logs, registry images, Pi-hole |
| `longhorn-sticky` | 1 | WaitForFirstConsumer | strict-local | Pod+volume affinity: anything node-local. Nothing uses it yet |

**Replicas need nodes with a Longhorn disk, not just nodes.** By default Longhorn puts each copy on a different node, and only Babbage and (once it joins) Turing hold Longhorn data (see `../01-longhorn/README.md`). So:

- A new `longhorn-duplicate` volume gets one of its two copies, and shows as Degraded, until Turing joins.
- Prometheus's volume was cut to one copy by hand while Babbage was alone (checked Dec 28, 2026), and other older ones may have been too. They won't gain a second copy by themselves: raise each one's replica count in the Longhorn UI after Turing joins.
- `longhorn-critical` volumes can't get their third copy with two storage nodes. Set `replicas_critical` to 2, or add a third storage node, before relying on it.

**`longhorn-bulk` is meant to be the cluster default**, so that a PVC that names no class gets it. Two things to know:

- **Apply it in the order in `infrastructure/local-path/README.md`.** k3s's own `local-path` is also marked default until it's removed, and a Flux-run copy that isn't the default replaces it.
- **The Longhorn chart marks its own `longhorn` class (3 replicas) as default too.** With more than one default, Kubernetes picks the newest class, and `longhorn` is newer than `longhorn-bulk` on this cluster. So name a class in every PVC until `../01-longhorn` turns that off (chart value `persistence.defaultClass`).

`kubectl get storageclass` shows which classes are marked `(default)` right now.

---

## Apply

```bash
terraform init -backend-config=../backend.hcl   # first time in a fresh clone; copy ../backend.hcl.example
terraform plan
terraform apply
```

Verify:

```bash
kubectl get storageclass
```

---

## Immutability Warning

`numberOfReplicas`, `dataLocality`, and `volumeBindingMode` are **immutable** after StorageClass creation. To change them:

1. `terraform destroy` (deletes the StorageClass resource — existing PVCs are unaffected)
2. Update the variable or parameter in `main.tf`
3. `terraform apply`

Existing PVCs retain the configuration they were created with. New PVCs pick up the updated StorageClass.

---

## Variables

| Variable | Default | Description |
| ---------- | --------- | ------------- |
| `replicas_critical` | `3` | Replicas for longhorn-critical |
| `replicas_duplicate` | `2` | Replicas for longhorn-duplicate |
| `replicas_bulk` | `1` | Replicas for longhorn-bulk |
| `kubeconfig_path` | `~/.kube/config` | Path to kubeconfig |
| `kubeconfig_context` | `""` | kubeconfig context (empty = current) |
