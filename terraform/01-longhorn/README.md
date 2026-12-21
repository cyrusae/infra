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

### Which nodes hold Longhorn data

Since the Dec 21, 2026 storage plan (Notion: Homelab > Storage), only Babbage
and Turing hold Longhorn data. The laptops have 256 to 512 GB OS SSDs and sit
on Wi-Fi; with 200% over-provisioning and 10% minimum free space, a default
disk on one of them could fill the disk k3s runs from, and every write to a
copy there would cross Wi-Fi.

So `create_default_disk_labeled_nodes` is `true`: a node gets a default disk
only if it carries `node.longhorn.io/create-default-disk=true` when it first
registers. No node gets that label on purpose:

- **Babbage** keeps the disk it already has; the setting doesn't touch
  existing disks.
- **Turing**'s disk lives at `/mnt/media/longhorn` on its 8 TB, not at
  `default_data_path`. Ansible adds it after Turing joins:
  `longhorn_disks` in `host_vars/turing.yml`, applied by
  `ansible/tasks/longhorn_disks.yml` from the k3s roles. Its `budget_gib`
  (1 TiB) becomes the disk's `storageReserved`, worked out from the drive's
  size, so Longhorn can't crowd out the media library. The task stops if
  `/mnt/media` isn't mounted.
- **Laptops** get none. They can still mount volumes whose data lives on
  Babbage or Turing.

**Apply this before any laptop joins k3s.** A laptop that registers while the
setting is off gets a default disk at `/mnt/storage/longhorn` on its OS SSD.
If that happens, remove it with the steps below (evict, then delete the disk).

Longhorn applies a changed `defaultSettings` value on `helm upgrade` (since
v1.3.0), so a normal plan and apply updates the existing cluster. Check after:

```bash
kubectl -n longhorn-system get settings.longhorn.io create-default-disk-labeled-nodes
```

The CNPG databases are pinned to Babbage and Turing separately, by the
`dawnfire.casa/storage=true` node label from Ansible host_vars
(`ansible/tasks/k3s_node_labels.yml`). Longhorn's label above only matters at
registration, so it can't do that job.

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
