# longhorn

Deploys Longhorn distributed storage via Helm.

**Apply order:** This is Layer 3, step 1. Apply before everything else.  
**Depends on:** `ansible/site.yml` (its `common` role installs `open-iscsi` and `nfs-common` on every node) and a healthy cluster from `ansible/site-k3s.yml`.

Storage classes are **not** managed here — see `../02-storage-classes/`.

---

## Prerequisites (Ansible's job)

`ansible/roles/common` installs these packages and enables `iscsid` on every node. By hand, it would be:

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

## Metrics

Prometheus scrapes `longhorn-manager` on port 9500. Two modules share that:

- **Here:** `networkPolicies.metricsScrapeSources` lets the Prometheus pods in the `monitoring` namespace through Longhorn's NetworkPolicy. Port 9500 also serves Longhorn's API, so keep that entry narrow.
- **`../08-prometheus-grafana`:** the ServiceMonitor that does the scraping, and the alert that reads it.

Apply this module before that one, or Prometheus reports Longhorn as down until you do.

---

## Apply

```bash
terraform init -backend-config=../backend.hcl   # first time in a fresh clone; copy ../backend.hcl.example
terraform plan
terraform apply
```

Longhorn takes several minutes on first install (image pulls + CRD registration). `timeout = 600` is set; if it exceeds this on a slow connection, re-run `terraform apply` — it will pick up where it left off.

---

## After Apply

Verify all pods are healthy before proceeding to `02-storage-classes/`:

```bash
kubectl get pods -n longhorn-system
kubectl get daemonset -n longhorn-system
```

Expect: one `longhorn-manager` pod per node, `longhorn-driver-deployer`, `longhorn-ui`, CSI driver pods.

---

## Upgrading Longhorn

**One minor version at a time**: Longhorn refuses to skip. `terraform/UPGRADES.md` has a worked example. For each step:

1. Check that every volume is Healthy in the Longhorn UI. Don't upgrade with a Faulted volume.
2. Set `chart_version` to the next minor, then `terraform plan` and `terraform apply`.
3. Upgrade the volumes' engines in the UI (Volume > Upgrade Engine) before the next step. Longhorn doesn't do this by itself here.

Also check the Longhorn release notes for the Kubernetes version it needs.

---

## Variables

| Variable | Default | Description |
| ---------- | --------- | ------------- |
| `chart_version` | `1.13.0` | Longhorn Helm chart version. One minor at a time (1.11 -> 1.12 -> 1.13); see `terraform/UPGRADES.md` |
| `namespace` | `longhorn-system` | Deployment namespace |
| `replica_count` | `3` | Replicas for volumes made by hand in the Longhorn UI. Storage classes set their own: our tiers in `../02-storage-classes/`, and the chart's `longhorn` class (3, the chart's default) |
| `storage_over_provisioning_percentage` | `200` | Over-provisioning headroom |
| `storage_minimal_available_percentage` | `10` | Refuse scheduling below this disk % |
| `default_data_path` | `/mnt/storage/longhorn` | Default disk path for nodes when they first register with Longhorn (see "Data path") |
| `create_default_disk_labeled_nodes` | `true` | Only nodes labelled for it get a default disk (see "Which nodes hold Longhorn data") |
| `kubeconfig_path` | `~/.kube/config` | Path to kubeconfig |
| `kubeconfig_context` | `""` | kubeconfig context (empty = current) |
