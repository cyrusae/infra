# local-path (Flux-managed)

Node-local storage for data that can be fetched again: model weights, build
caches, scratch space. It's Rancher's `local-path-provisioner`, the same
software k3s bundles, but run by Flux so we control its settings.

## Why not k3s's copy

k3s rewrites the manifests of its built-in components on every start. Its
`local-storage` manifest makes `local-path` the cluster's **default**
StorageClass and keeps volumes under `/var/lib/rancher/k3s/storage`, which on
Babbage is the 120 GB OS SSD. So any PVC that named no class, or any chart that
left `storageClassName` empty, would have landed on the disk k3s and etcd run
from, and changing the default by hand would have been undone at the next
restart.

So k3s's copy is disabled (`disable: [..., local-storage]` in the k3s config
templates in `ansible/roles/k3s_primary` and `k3s_secondary`), and this one
replaces it:

| | k3s's copy | This one |
|---|---|---|
| Default class | yes | **no** (`longhorn-bulk` is, `terraform/02-storage-classes`) |
| Where volumes live | `/var/lib/rancher/k3s/storage` (OS disk) | per node, from `nodePathMap`: Babbage's `/mnt/storage/local-path` (the 1 TB data disk), Turing's `/mnt/media/local-path` (the 8 TB) |
| Laptops | anywhere | refused: no entry in `nodePathMap`, and the class only allows nodes labelled `dawnfire.casa/storage=true` |
| New volume while a drive is missing | made on the OS disk | refused: the setup script needs a marker file that Ansible writes only on the mounted drive |
| Existing volume while a drive is missing | empty folder on the OS disk | pod doesn't start: volume type `local`, which Kubernetes never creates |
| Version | whatever k3s bundles | pinned tag (`gitrepository.yaml`), bumped by Renovate |

The class keeps the name `local-path`, so Ollama's PVC (`terraform/16-ollama`)
doesn't change.

## Missing drives

Turing's drives are mounted `nofail`, so Turing boots even if one is missing.
Without these guards, local-path would then quietly use the SSD, because the
provisioner creates folders itself: its helper pod mounts the parent folder as
`DirectoryOrCreate` and runs `mkdir -p` (provisioner.go, v0.0.39), and the
chart's default volume type, `hostPath`, mounts each volume the same way.

1. **A marker file.** `ansible/tasks/local_path_dirs.yml` (from the k3s roles,
   driven by `local_path_dirs` in host_vars) checks the drive is mounted, then
   creates the folder with `.dawnfire-local-path` inside.
2. **A setup script that checks for it.** `configmap.setup` in
   `helmrelease.yaml` refuses to create a volume whose parent folder has no
   marker. A folder made on the OS disk while the drive was missing has none,
   so creating the volume fails with a message saying so.
3. **Volume type `local`.** Kubernetes' local volumes need their path to
   exist, so if a drive is missing after a reboot, a volume's pod fails to
   start instead of writing into an empty folder on the OS disk.

Babbage gets the same treatment, though its `/mnt/storage` isn't `nofail`.
Longhorn needs none of this: it keeps an ID file in each disk folder and marks
a disk not ready without it.

**What goes here:** only data you can re-download or rebuild. A `local-path`
volume lives on one node's disk, with no second copy, no Longhorn snapshots and
no backups, and its pod is tied to that node. Anything you'd miss goes on
`longhorn-bulk`.

## Cutover (once, in this order)

Checked Dec 27, 2026: no PersistentVolume used `local-path`, so k3s's copy can
go without losing anything. Check again right before step 1:

```bash
kubectl get pv -o custom-columns=NAME:.metadata.name,CLASS:.spec.storageClassName | grep local-path
```

It should print nothing. If it prints a volume, stop: k3s's uninstall would
leave that volume without a provisioner.

Step 1 has to come before step 3: this copy's StorageClass has the same name as
k3s's, so the HelmRelease would fail while k3s's exists. Step 2 can happen any
time, and may already be done. If it's first, the cluster has two defaults for
a while, and Kubernetes uses the newer class, which is `longhorn-bulk`.

1. **Remove k3s's copy.** After this PR is merged:

   ```bash
   ansible-playbook -i inventory/hosts.ini site-k3s.yml --ask-vault-pass --limit babbage
   ssh babbage sudo systemctl restart k3s
   ```

   The playbook writes the new config file but doesn't restart k3s for it; it
   prints a warning that a restart is needed, and the second command is that
   restart. The Kubernetes API is down while k3s starts, since Babbage is the
   only server; running pods stay up. On restart k3s uninstalls the disabled
   addon. The playbook run also creates `/mnt/storage/local-path` and its marker
   file. The same restart turns on etcd's metrics
   (`terraform/08-prometheus-grafana/README.md`, "Turning on etcd metrics").
   Check:

   ```bash
   kubectl get storageclass                                   # no local-path
   kubectl -n kube-system get deploy local-path-provisioner   # NotFound
   ssh babbage cat /mnt/storage/local-path/.dawnfire-local-path
   ```

2. **Make `longhorn-bulk` the default.**

   ```bash
   cd terraform/02-storage-classes && terraform init && terraform plan -out plan.out
   ```

   The plan should change one annotation on `longhorn-bulk` and nothing else.
   Apply it, then `kubectl get storageclass` shows `longhorn-bulk (default)`.

3. **Start this one.** Delete the `suspend: true` line from
   `clusters/babbage/local-path.yaml` in its own commit and merge it. Within
   about 11 minutes (or `flux reconcile kustomization flux-system`):

   ```bash
   flux get helmreleases -A | grep local-path
   kubectl -n local-path-storage get pods                     # Running
   kubectl get storageclass local-path                        # present, not (default)
   ```

4. **Optional smoke test:** a 1 Gi PVC on `local-path` with a pod that writes a
   file. Its folder should appear under `/mnt/storage/local-path/` on Babbage,
   `kubectl get pv` should show it as a `local` volume pinned to Babbage, and
   deleting the PVC should remove the folder.

**If step 3 goes wrong:** put `suspend: true` back. To return to k3s's copy,
remove `local-storage` from the `disable` lists and rerun step 1; k3s then
reinstalls it, default annotation and all.

## Adding a node

Three places, all with the same path:

1. `nodePathMap` in `helmrelease.yaml`.
2. `local_path_dirs` in the node's Ansible host_vars (path and the drive's
   mount point).
3. `dawnfire.casa/storage: "true"` in the node's `k3s_node_labels`.

Then run `site-k3s.yml --limit <node>`. Turing is already listed in all three;
its folder and marker appear the first time that runs after it joins.

## Upgrading

Renovate's flux manager bumps the tag in `gitrepository.yaml`. Bump
`image.tag` in `helmrelease.yaml` in the same PR; Renovate doesn't read
HelmRelease values. The helper image (`helperImage.tag`, busybox) is pinned
there too and is bumped by hand. Releases:
<https://github.com/rancher/local-path-provisioner/releases>. v0.0.36
started rejecting helper pod templates with privileged or hostPath settings
(we use the chart's default template); v0.0.37 ships the image without a
shell.
