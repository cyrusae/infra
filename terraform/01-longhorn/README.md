# longhorn

Deploys Longhorn distributed storage via Helm.

**Apply order:** This is Layer 3, step 1. Apply before everything else.  
**Depends on:** Ansible `layer1-base` having installed `open-iscsi` and `nfs-client` on all nodes, and `layer2-k3s` having a healthy 3-node cluster.

Storage classes are **not** managed here — see `../storage-classes/`.

---

## Prerequisites (Ansible's job)

Each node must have these packages before applying:

```bash
sudo apt install open-iscsi nfs-common
sudo systemctl enable --now iscsid
```

If Longhorn manager pods are stuck in `Init` or `CrashLoopBackOff`, missing node prerequisites are the first thing to check:

```bash
kubectl get pods -n longhorn-system
kubectl describe pod -n longhorn-system <manager-pod>
```

---

## Data path

Longhorn keeps volume data on each node's default disk, at `default_data_path`
(`/mnt/storage/longhorn`, on the big drive Ansible's `storage` role mounts at
`/mnt/storage`). Longhorn's own default is `/var/lib/longhorn/`, which sits on
the OS disk and fills it.

**This setting only applies when a node first registers with Longhorn.**
Changing it and re-applying does not move existing disks. A node that already
has a Longhorn disk keeps it until you change that node's disks yourself.

**Mount `/mnt/storage` before the node joins k3s.** If the drive isn't mounted
yet, the default disk can end up in a plain `/mnt/storage/longhorn` directory
on the OS disk, and the `storage` role will then refuse to mount over the
non-empty `/mnt/storage`. Don't pre-create `/mnt/storage/longhorn` before the
mount for the same reason.

A node that rejoins the cluster may still have an old Longhorn node object.
Check with `kubectl -n longhorn-system get nodes.longhorn.io`; a stale entry
keeps its old disks instead of getting a new default disk.

### Moving an existing node's data (e.g. Babbage)

Add a disk at the new path, then evict the old one. Longhorn copies replicas
over while volumes stay attached. Disk names are under `spec.disks` in
`kubectl -n longhorn-system get nodes.longhorn.io <node> -o yaml`.

```bash
# 1. Add the new disk
kubectl -n longhorn-system patch nodes.longhorn.io <node> --type merge -p \
  '{"spec":{"disks":{"storage":{"path":"/mnt/storage/longhorn","diskType":"filesystem","allowScheduling":true,"evictionRequested":false,"storageReserved":0,"tags":[]}}}}'

# 2. Stop scheduling on the old disk and evict its replicas
kubectl -n longhorn-system patch nodes.longhorn.io <node> --type merge -p \
  '{"spec":{"disks":{"<old-disk-name>":{"allowScheduling":false,"evictionRequested":true}}}}'

# 3. Watch until the old disk holds no replicas
kubectl -n longhorn-system get nodes.longhorn.io <node> -o jsonpath='{.status.diskStatus}' | jq

# 4. Remove the old disk (delete its key from spec.disks)
kubectl -n longhorn-system patch nodes.longhorn.io <node> --type json -p \
  '[{"op":"remove","path":"/spec/disks/<old-disk-name>"}]'
```

---

## Apply

```bash
terraform init
terraform plan
terraform apply
```

Longhorn takes several minutes on first install (image pulls + CRD registration). `timeout = 600` is set; if it exceeds this on a slow connection, re-run `terraform apply` — it will pick up where it left off.

---

## After Apply

Verify all pods are healthy before proceeding to `storage-classes/`:

```bash
kubectl get pods -n longhorn-system
kubectl get daemonset -n longhorn-system
```

Expect: one `longhorn-manager` pod per node, `longhorn-driver-deployer`, `longhorn-ui`, CSI driver pods.

---

## Upgrading Longhorn

Update `chart_version` in `variables.tf` (or override via `terraform.tfvars`), then:

```bash
terraform plan   # review what changes
terraform apply
```

Longhorn upgrades are typically safe rolling upgrades. Check the Longhorn release notes for any version-specific migration steps.

---

## Variables

| Variable | Default | Description |
| ---------- | --------- | ------------- |
| `chart_version` | `1.13.0` | Longhorn Helm chart version. One minor at a time (1.11 -> 1.12 -> 1.13); see `terraform/UPGRADES.md` |
| `namespace` | `longhorn-system` | Deployment namespace |
| `replica_count` | `3` | Default replica count for Longhorn's own default storage class (not our custom tiers) |
| `storage_over_provisioning_percentage` | `200` | Over-provisioning headroom |
| `storage_minimal_available_percentage` | `10` | Refuse scheduling below this disk % |
| `default_data_path` | `/mnt/storage/longhorn` | Default disk path for nodes when they first register with Longhorn (see "Data path") |
| `kubeconfig_path` | `~/.kube/config` | Path to kubeconfig |
| `kubeconfig_context` | `""` | kubeconfig context (empty = current) |
