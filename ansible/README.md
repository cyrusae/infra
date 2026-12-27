# Ansible -- Layer 1 Base OS Configuration

Handles everything below Kubernetes. Run against fresh Ubuntu Server installs.
After this playbook succeeds, nodes are ready for K3s bootstrap (Layer 2).

## Structure

### Order reference

```markdown
* site.yml
* site-k3s.yml
* inventory
* group_vars
* roles

1. common
2. laptop
3. desktop
4. babbage_quirks
5. tailscale
6. k3s_primary
7. k3s_secondary
8. k3s_agent
9. k3s_cli
10. gitops_clone
```

### File tree

```bash
ansible/
├── site.yml                          # Layer 1: base OS (run first)
├── site-k3s.yml                      # Layer 2: K3s bootstrap (run second)
│
├── inventory/
│   ├── hosts.ini                     # node groups: desktops, laptops, homelab_nodes, k3s_*, kiosk, tailscale_subnet_routers
│   └── host_vars/
│       ├── babbage.yml               # isolcpus, node_ip, tailscale_hostname, tailscale_exit_node
│       └── kabandha.yml              # node_ip, tailscale_hostname
│
├── group_vars/
│   └── all/
│       ├── main.yml                  # github_username, dotfiles_repo, k3s_primary_*, tailscale_subnet, etc.
│       └── vault.yml                 # ENCRYPTED: vault_tailscale_authkey (and future secrets)
│
└── roles/
    ├── common/
    │   ├── tasks/main.yml            # packages, rust, cargo tools, dotfiles, NVIDIA toolkit, chrony
    │   └── handlers/main.yml
    │
    ├── network/
    │   ├── tasks/main.yml            # DHCP client ID = MAC, fixed MAC (optional), one public DNS setting per machine, resolv.conf -> stub
    │   ├── tasks/{resolved,networkmanager,networkd,dns}.yml
    │   └── templates/                # NM conf.d defaults, netplan drop-in, resolved drop-in
    │
    ├── laptop/
    │   ├── tasks/main.yml            # power management: mask sleep, logind.conf, consoleblank; Wi-Fi off once wired
    │   └── handlers/main.yml
    │
    ├── desktop/
    │   ├── tasks/main.yml            # placeholder (generic desktops: Babbage, Turing)
    │   └── handlers/main.yml
    │
    ├── babbage_quirks/
    │   ├── tasks/main.yml            # isolcpus=3,7 GRUB parameter (Babbage only)
    │   └── handlers/main.yml
    │
    ├── tailscale/
    │   ├── defaults/main.yml         # tailscale_subnet_router: true for hosts in [tailscale_subnet_routers]
    │   ├── tasks/main.yml            # install, bring up; subnet routes only on [tailscale_subnet_routers]; accept-routes and Tailscale DNS off everywhere; exit node on Babbage
    │   └── handlers/main.yml
    │
    ├── k3s_primary/
    │   ├── tasks/main.yml            # install with cluster-init, fetch token, verify SANs
    │   └── templates/
    │       └── k3s-config.yaml.j2   # cluster-init, node-ip, tls-san, disable traefik
    │
    ├── k3s_secondary/
    │   ├── tasks/main.yml            # join cluster using token from primary hostvars
    │   └── templates/
    │       └── k3s-config.yaml.j2   # server, token, node-ip, tls-san, disable traefik
    │
    ├── k3s_cli/
    │   └── tasks/main.yml            # control-plane servers: pinned flux CLI (flux_version), admin kubeconfig -> ~/.kube/config for the login user
    │
    └── gitops_clone/
        ├── defaults/main.yml         # repo URLs (fetch HTTPS, push SSH), branch, ~/infra, login pull timeout
        └── tasks/main.yml            # control-plane servers: clone this repo, fast-forward only, pull on login via ~/.zprofile
```

### The GitOps clone on control-plane servers

`gitops_clone` (Play 5 of `site-k3s.yml`, with `k3s_cli`) keeps a clone of this repo at `~/infra` on Babbage and any `[k3s_control]` host. Every SSH or mosh login fast-forwards it, with a 10-second cap so a dead network can't hang the login. If it can't fast-forward, the login prints a warning and leaves the clone alone.

- **Fetch is HTTPS, push is SSH.** Pulls need no credentials. Pushes are signed by your own key through agent forwarding, so connect with `ssh -A babbage` when you mean to push. No key that can write to this repo lives on the node.
- **Fast-forward only, never reset.** Unpushed commits or edits made on the node are never overwritten, by the login hook or by Ansible.
- **Edit, commit, push, reconcile.** Don't `kubectl apply` from the clone; push and run `flux reconcile source git flux-system` so the remote stays the only source of truth.

## Before Running

1. Update `group_vars/all.yml` with your actual GitHub username and dotfiles repo path
2. Confirm your dotfiles repo has an `nvim-server` stow package (minimal config, no LazyVim)
3. Confirm SSH access works: `ansible -i inventory/hosts.ini all -m ping`
4. Decide on Tailscale auth key strategy (see note in site.yml)

```bash
# Before running any playbooks on a new control machine:
cd ansible/
uv venv
source .venv/bin/activate

uv pip install ansible ansible-dev-tools
uv run python -m ansible galaxy collection install -r requirements.yml -p ./collections --upgrade
```

ansible-lint *will* be a miserable fuck about not being able to find its friends otherwise.

## Usage

```bash
# Full run against all nodes
ansible-playbook -i inventory/hosts.ini site.yml --ask-vault-pass

# Single node
ansible-playbook -i inventory/hosts.ini site.yml --limit babbage

# Dry run (check mode)
ansible-playbook -i inventory/hosts.ini site.yml --check

# Just packages (useful for adding a new tool later)
ansible-playbook -i inventory/hosts.ini site.yml --tags packages
```

## Procedures (`ops-*.yml`)

`site.yml` and `site-k3s.yml` describe what the nodes should look like. The `ops-*.yml` playbooks are procedures: they do one operation the same way every time, so it never has to be done by hand. They sit next to `site.yml`, not in a subfolder, because Ansible only loads `group_vars/` from beside the playbook or the inventory.

| Playbook | What it does | Typical run |
| --- | --- | --- |
| `ops-reboot.yml` | Workers one at a time: drain, reboot, wait for Ready, uncordon. Babbage last: etcd member check, snapshot copied off, confirm, reboot, check `isolcpus` and `/mnt/storage`, wait for pods and Flux | `--limit aida`, or `-e only_if_needed=true` on patch day |
| `ops-k3s-upgrade.yml` | Refuses an unhealthy cluster, shows running vs pinned, upgrades Babbage through `k3s_primary` (all its guards), then each agent that's behind, drained one at a time; verifies versions and health | after bumping `k3s_version`; `--check` first |
| `ops-etcd-drill.yml` | Copies the newest etcd snapshot off Babbage, restores *that copy* into a throwaway etcd on spare ports, checks the key namespaces and the SealedSecrets key came back. Logs to `~/k3s-snapshots/drill-log.tsv` | monthly; `-e etcd_drill_host=aida` to restore away from Babbage |

All three take `--ask-vault-pass` like the rest. Shared steps live in `roles/k3s_maintenance` (drain, uncordon, health) and `roles/k3s_primary/tasks/{etcd_preflight,snapshot}.yml`.

### Drift check

`scripts/drift-check.py` runs `site.yml --check --diff` and sorts the result into drift (would change), couldn't check (failed in check mode) and unreachable. It writes a full report with diffs to `~/.local/state/infra-drift/` and posts a summary to Discord when `DRIFT_DISCORD_WEBHOOK` is set. Shell and command tasks are skipped in check mode, so they never appear.

```bash
ANSIBLE_VAULT_PASSWORD_FILE=~/.ansible_vault_pass scripts/drift-check.py
scripts/drift-check.py site.yml site-k3s.yml --limit babbage
```

`scripts/systemd/` has a weekly user timer for Astraeus; install steps are in `infra-drift.timer`. A task that shows up as drift on every run isn't idempotent: fix the task, not the node.

## What This Installs

**apt:** zsh, fzf, zsh-autosuggestions, zsh-syntax-highlighting, git, curl, wget, chrony, mosh, ripgrep, fd-find, bat, btop, ncdu, tmux,
glances, jq, neovim, zellij, build-essential, stow, nvidia-container-toolkit, open-iscsi, nfs-common

**GitHub releases:** yq, lazygit, tealdeer (tldr)

**cargo (via rustup):** eza, zoxide, lf, zellij

**install scripts:** starship, uv

**dotfiles:** clones repo, runs stow for: zsh, starship, git, zellij, lf, nvim-server

## Not covered by `site.yml`

- [x] Storage mount (`/mnt/storage`) -- `roles/storage` runs in `site.yml`, but only acts on a node once you name its drive *(See below)*
- [x] K3s installation (separate playbook: site-k3s.yml)

## `mnt` issue

Each machine needs a `/mnt/storage`. This should go on the largest available drive. The question of "largest available drive" varies per individual machine, so you pick it.

`site.yml` runs `roles/storage` on every node. Where `/mnt/storage` is already mounted it does nothing. Otherwise it prints the largest non-OS disk it can see and changes nothing, until you set `storage_device` (e.g. `"sdb"`) in that node's `host_vars`. Then it mounts that device by UUID, formatting it as ext4 only if it's completely blank (no filesystem, partition table or other signature). It stops instead of formatting anything else, and stops if `/mnt/storage` already has files in it.

```bash
ansible-playbook -i inventory/hosts.ini site.yml --tags storage --limit <node> --check --diff
```

### More than one drive (`storage_disks`)

A node with several data drives lists them in `storage_disks` in its `host_vars` instead of setting `storage_device`. Each entry is its own drive and its own mount point; nothing is pooled. Every check above runs once per drive.

```yaml
storage_disks:
  - match:                    # pick the drive by what it is...
      model: "ST8000VN*"      # as `lsblk -o NAME,MODEL` shows it; * matches anything
      min_size_gib: 7000
    path: /mnt/media
    label: media              # optional; set only when the role formats the drive
    opts: defaults,nofail     # optional; default "defaults"
  - device: /dev/disk/by-id/ata-ST4000VN006-XXXXXX_SERIAL   # ...or by its ID (whole disk, no -part suffix)
    path: /mnt/backup
    label: backup
    opts: defaults,nofail
```

- Each entry names its drive with exactly one of `match` or `device`.
- `match` checks every fixed disk that isn't the OS disk against the model and minimum size. Exactly one has to fit, or the run stops; a second drive of the same model, or a missing one, is never guessed at. The role then uses that disk's `/dev/disk/by-id` path and prints which disk it picked, so a `--check` run shows the choice before anything is formatted. A replacement drive of the same model needs no edit.
- For `device`, use `/dev/disk/by-id/...` (`ls -l /dev/disk/by-id/ | grep -v part`). A bare `sdb` still works, but can name a different drive once drives are added or moved.
- `fstype` (default `ext4`) is only used to format a blank drive. A drive that already has a filesystem is mounted as whatever it is.
- `nofail` lets the machine boot without that drive. Anything writing to the mount point while the drive is missing writes to the OS disk instead; the role then refuses to mount over the non-empty folder on its next run.
- `/mnt/storage` is still created as a folder on every node, so Longhorn's default disk (`/mnt/storage/longhorn`) has somewhere to go. To put it on one of the listed drives instead, add an entry with `path: /mnt/storage`.
- With `storage_disks` empty (the default), the role builds a one-item list from `storage_device` and `/mnt/storage`, so nodes that don't set it behave exactly as before.

Turing is the first node to use this: see `inventory/host_vars/turing.yml`.

The manual steps below still work if you'd rather do it by hand.

After `site.yml` completes and before running `site-k3s.yml`, mount the storage drive on each node. K3s and Longhorn expect `/mnt/storage` to exist and be on the correct drive before they start.

**On each node, repeat these steps:**

First, identify which device is your storage drive:

```bash
lsblk
```

Look for the drive that isn't your OS drive. It will show up without a mountpoint. Note the device name — something like `/dev/sdb` or `/dev/nvme0n1`.

To wipe:

```bash
sudo wipefs --all /dev/sdX
```

If the drive is new or was wiped, create a filesystem on it:

```bash
sudo mkfs.ext4 /dev/sdX    # replace sdX with your actual device name
```

Skip this if the drive already has a filesystem and data you want to keep.

Create the mount point:

```bash
sudo mkdir -p /mnt/storage
```

Mount it temporarily to verify it works:

```bash
sudo mount /dev/sdX /mnt/storage
df -h /mnt/storage           # should show the drive's capacity
```

Add it to `/etc/fstab` so it survives reboots:

```bash
# Get the drive's UUID (more stable than device names like /dev/sdb)
sudo blkid /dev/sdX

# Edit fstab
sudo nano /etc/fstab

# Add this line at the bottom (replace UUID with your actual value):
UUID=your-uuid-here   /mnt/storage   ext4   defaults   0   2
```

Verify fstab is correct before rebooting:

```bash
sudo mount -a    # mounts everything in fstab -- if this errors, fix fstab before continuing
```

**Node-specific notes:**

- **Babbage:** 1TB drive at `/mnt/storage` (mounted by hand). No room for a third drive; the 4TB and 8TB went to Turing instead.
- **Turing:** 8TB at `/mnt/media`, 4TB at `/mnt/backup`, both through `storage_disks`.
- **Epimetheus:** retired Dec 2026.
- **Kabandha:** ~500GB drive at `/mnt/storage`

Using UUID in fstab rather than the device name (`/dev/sdb`) is important — device names can change if drives are added or the boot order changes. UUID is stable.

## site-k3s.yml — Layer 2 K3s Bootstrap

Run this after `site.yml` has completed on all nodes **and** after the `/mnt/storage` mounts have been done manually on each node.

```bash
ansible-playbook -i inventory/hosts.ini site-k3s.yml --ask-vault-pass
# or
ansible-playbook -i inventory/hosts.ini site-k3s.yml --vault-password-file ~/.ansible_vault_pass
```

### What it does

Three plays run in order:

**Play 1 — Babbage (primary control plane):** Writes `config.yaml`, installs K3s with `--cluster-init` (embedded etcd, HA mode), waits for the node to reach Ready state, fetches the join token, installs `etcdctl`, and fetches the kubeconfig.

**Play 2 — Epimetheus then Kabandha (secondary control plane):** Joins each node to the cluster one at a time (`serial: 1`) using the token from Play 1. Running serially avoids etcd join race conditions.

**Play 3 — Verification (runs on Babbage):** Checks all nodes are Ready and confirms 3 voting etcd members exist.

### After it completes

The kubeconfig fetched to `~/.kube/config-babbage` will have `127.0.0.1` as the server address. Replace it with the Tailscale hostname for remote access:

```bash
sed -i 's/127.0.0.1/babbage.neon-cosmological.ts.net/' ~/.kube/config-babbage
```

Then either merge it into `~/.kube/config` or point kubectl at it directly:

```bash
export KUBECONFIG=~/.kube/config-babbage
kubectl get nodes
```

Subnet routers are the hosts in `[tailscale_subnet_routers]` in `inventory/hosts.ini` (Babbage and Aida). They advertise `tailscale_subnet` so tailnet devices away from home can reach the LAN; every other node advertises nothing, and no node accepts routes. To change who routes, move a host in or out of that group and rerun `site.yml`.

Route advertisement and exit node capability also need to be approved in the Tailscale admin console whenever a node starts advertising — Ansible brings Tailscale up but can't approve routes on your behalf. When a node stops advertising, its old route shows as "no longer advertised" there; untick it in the same dialog:

```text
https://login.tailscale.com/admin/machines
Machines → ... → Edit route settings → approve subnet routes (subnet routers) + exit node (Babbage only)
```

### What comes next

Layer 3 onward is Terraform. Order matters:

1. Longhorn
2. MetalLB
3. cert-manager
4. Traefik
5. Monitoring (Prometheus, Grafana, Loki, Alertmanager)
6. Services (Pi-hole, registry, Nextcloud)
