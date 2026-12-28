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
| Where volumes live | `/var/lib/rancher/k3s/storage` (OS disk) | per node, from `nodePathMap`: Babbage's `/mnt/storage/local-path` (the 1 TB data disk) |
| Laptops | anywhere | refused: no entry in `nodePathMap`, and the class only allows nodes labelled `dawnfire.casa/storage=true` |
| Version | whatever k3s bundles | pinned tag (`gitrepository.yaml`), bumped by Renovate |

The class keeps the name `local-path`, so Ollama's PVC (`terraform/16-ollama`)
doesn't change.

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

The order matters for two reasons. This copy's StorageClass has the same name
as k3s's, so the HelmRelease would fail while k3s's exists. And until k3s's
copy is gone, making `longhorn-bulk` the default would leave the cluster with
two defaults.

1. **Remove k3s's copy.** After this PR is merged:

   ```bash
   ansible-playbook -i inventory/hosts.ini site-k3s.yml --ask-vault-pass --limit babbage
   ```

   The config file changes, so the role restarts k3s on Babbage: a short outage
   for the whole cluster while Babbage is the only server. On restart k3s
   uninstalls the disabled addon. Check:

   ```bash
   kubectl get storageclass                                   # no local-path
   kubectl -n kube-system get deploy local-path-provisioner   # NotFound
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
   and deleting the PVC should remove it.

**If step 3 goes wrong:** put `suspend: true` back. To return to k3s's copy,
remove `local-storage` from the `disable` lists and rerun step 1; k3s then
reinstalls it, default annotation and all.

## Adding a node

Add it to `nodePathMap` in `helmrelease.yaml`, and make sure it carries
`dawnfire.casa/storage=true` (its Ansible host_vars). For Turing, wait until
there's a mount check like `ansible/tasks/longhorn_disks.yml` has: its drives
are mounted `nofail`, so if the 8 TB were missing, a folder on `/mnt/media`
would quietly be on the SSD instead.

## Upgrading

Renovate's flux manager bumps the tag in `gitrepository.yaml`. Bump
`image.tag` in `helmrelease.yaml` in the same PR; Renovate doesn't read
HelmRelease values. The helper image (`helperImage.tag`, busybox) is pinned
there too and is bumped by hand. Releases:
<https://github.com/rancher/local-path-provisioner/releases>. v0.0.36
started rejecting helper pod templates with privileged or hostPath settings
(we use the chart's default template); v0.0.37 ships the image without a
shell.
