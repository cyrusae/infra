# Ansible -- Layer 1 Base OS Configuration

Handles everything below Kubernetes. Run against fresh Ubuntu Server installs.
After this playbook succeeds, nodes are ready for K3s bootstrap (Layer 2).

## Structure

The tree of roles, with a line on each, is in the [root README](../README.md#ansible), so that there's only one to keep current. The order things run in is the order of plays in each file:

- **`site.yml`**, on every node unless noted: `common`, `storage`, `zswap`, `network`, `display`, then `laptop` (laptops), `desktop` and `display_btop` (desktops), `babbage_quirks` (Babbage), `display_kiosk` (the `[kiosk]` group), `tailscale` (every node), `postgres_state` and `buildkit_host` (Babbage).
- **`site.yml`**, on every node unless noted: `common`, `storage`, `network`, `display`, then `laptop` (laptops), `desktop` and `display_btop` (desktops), `babbage_quirks` (Babbage), `display_kiosk` (the `[kiosk]` group), `tailscale` and `rex` (every node), `postgres_state` and `buildkit_host` (Babbage).
- **`site-k3s.yml`**: see [below](#site-k3syml--layer-2-k3s-bootstrap).

### The GitOps clone on control-plane servers

`gitops_clone` (Play 5 of `site-k3s.yml`, with `k3s_cli`) keeps a clone of this repo at `~/infra` on Babbage and any `[k3s_control]` host. Every SSH or mosh login fast-forwards it, with a 10-second cap so a dead network can't hang the login. If it can't fast-forward, the login prints a warning and leaves the clone alone.

- **Fetch is HTTPS, push is SSH.** Pulls need no credentials. Pushes are signed by your own key through agent forwarding, so connect with `ssh -A babbage` when you mean to push. No key that can write to this repo lives on the node.
- **Fast-forward only, never reset.** Unpushed commits or edits made on the node are never overwritten, by the login hook or by Ansible.
- **Edit, commit, push, reconcile.** Don't `kubectl apply` from the clone; push and run `flux reconcile source git flux-system` so the remote stays the only source of truth.

## Before Running

1. Check `group_vars/all/main.yml`: GitHub username, dotfiles repo, pinned versions
2. Check that the dotfiles repo has a stow package for each name in `stow_packages` there, including `nvim-server` (minimal config, no LazyVim)
3. Put the secrets in `group_vars/all/vault.yml` (encrypted; `vault.yml.example` lists them). `vault_tailscale_authkey` has to be a current key, reusable and untagged, because each node uses it twice: once for itself and once for its Rex server
4. Confirm SSH access works: `ansible -i inventory/hosts.ini all -m ping`

```bash
# Before running any playbooks on a new control machine:
cd ansible/
uv venv
source .venv/bin/activate

uv pip install ansible ansible-dev-tools
uv run python -m ansible galaxy collection install -r requirements.yml -p ./collections --upgrade
```

ansible-lint *will* be a miserable fuck about not being able to find its friends otherwise.

### Adding a machine

1. Add it to `[desktops]` or `[laptops]` in `inventory/hosts.ini`.
2. Create `inventory/host_vars/<name>.yml`. **It needs `node_ip` before the machine can join k3s**: the k3s config templates use it and there's no default, so `site-k3s.yml` stops without it. A control-plane server also needs `tailscale_hostname`.
3. Run `site.yml --limit <name>`.
4. Add it to `[k3s_agents]` (worker) or `[k3s_control]` (server) and run `site-k3s.yml --limit babbage,<name>`. Babbage has to be included, because the join token is read from it. The run also writes any k3s config change that's waiting for Babbage.

## Usage

```bash
# Full run against all nodes
ansible-playbook -i inventory/hosts.ini site.yml --ask-vault-pass

# Single node
ansible-playbook -i inventory/hosts.ini site.yml --limit babbage

# Dry run (check mode)
ansible-playbook -i inventory/hosts.ini site.yml --check

# Just OS updates: upgrades every installed package, says if a reboot is needed.
# Doesn't install a tool you've just added to the list; run the whole playbook for that.
ansible-playbook -i inventory/hosts.ini site.yml --tags packages
```

## Procedures (`ops-*.yml`)

`site.yml` and `site-k3s.yml` describe what the nodes should look like. The `ops-*.yml` playbooks are procedures: they do one operation the same way every time, so it never has to be done by hand. They sit next to `site.yml`, not in a subfolder, because Ansible only loads `group_vars/` from beside the playbook or the inventory.

| Playbook | What it does | Typical run |
| --- | --- | --- |
| `ops-reboot.yml` | Workers one at a time: drain, reboot, wait for Ready, uncordon. Babbage last: etcd member check, snapshot copied off, confirm, reboot, check `isolcpus` and `/mnt/storage`, wait for pods and Flux | `--limit aida`, or `-e only_if_needed=true` on patch day |
| `ops-k3s-upgrade.yml` | Refuses an unhealthy cluster, shows running vs pinned, upgrades Babbage through `k3s_primary` (all its guards), then each agent that's behind, drained one at a time; verifies versions and health | after bumping `k3s_version`; `--check` first |
| `ops-etcd-drill.yml` | Copies the newest etcd snapshot off Babbage, restores *that copy* into a throwaway etcd on spare ports, checks the key namespaces and the SealedSecrets key came back. Logs to `~/k3s-snapshots/drill-log.tsv` | monthly; `-e etcd_drill_host=aida` to restore away from Babbage |

All three take `--ask-vault-pass` like the rest. Shared steps live in `roles/k3s_maintenance` (drain, uncordon, health) and `roles/k3s_primary/tasks/{etcd_preflight,snapshot}.yml`. The health check skips paused Flux apps and failed build pods, since waiting doesn't change either.

### Drift check

`scripts/drift-check.py` runs `site.yml --check --diff` and sorts the result into drift (would change), couldn't check (failed in check mode) and unreachable. It writes a full report with diffs to `~/.local/state/infra-drift/` and posts a summary to Discord when `DRIFT_DISCORD_WEBHOOK` is set. Shell and command tasks are skipped in check mode, so they never appear.

```bash
ANSIBLE_VAULT_PASSWORD_FILE=~/.ansible_vault_pass scripts/drift-check.py
scripts/drift-check.py site.yml site-k3s.yml --limit babbage
```

`scripts/systemd/` has a weekly user timer for Astraeus; install steps are in `infra-drift.timer`. A task that shows up as drift on every run isn't idempotent: fix the task, not the node.

## What This Installs

The lists are in `roles/common/tasks/main.yml`. In short:

- **apt:** zsh and its add-ons, fzf, git, curl, wget, chrony, mosh, ripgrep, fd, bat, btop, ncdu, glances, jq, tmux, neovim, stow, build tools, unattended-upgrades (see [below](#updates-between-runs)), and what Longhorn needs (open-iscsi, nfs-common). It also upgrades every installed package, unless `common_apt_upgrade` is false.
- **NVIDIA:** the container toolkit on every node; the driver on desktops (`roles/desktop`).
- **GitHub releases:** yq, lazygit, tealdeer (tldr)
- **cargo (via rustup):** eza, zoxide, lf, zellij, yame
- **install scripts:** starship, uv
- **Rex's apt repo (`roles/rex`):** Rex, the terminal server for the iPhone and Mac apps. See [below](#rex)
- **dotfiles:** clones the repo and runs stow for each name in `stow_packages`

## Updates between runs

Each node patches itself once a day, so the ordinary part of an apt list never needs you:

| What | Who installs it | Set in |
| --- | --- | --- |
| Ubuntu's security and ordinary fixes, kernels included | the node, daily | `roles/common/tasks/auto_updates.yml` |
| Tailscale | the node, daily | `roles/tailscale` |
| Rex | the node, daily; a running server keeps its version until it restarts | `roles/rex` |
| Postgres minor versions (Babbage) | the node, daily | `roles/postgres_state` |
| NVIDIA driver and container toolkit | you, with `site.yml` | `roles/desktop` blocks the driver from the daily run |
| k3s, a new Ubuntu release, a Postgres major | you, on purpose | `ops-k3s-upgrade.yml`; the others by hand |

- **Restarts:** after a library update, Ubuntu restarts the services that use it, for a few seconds each. k3s is excluded, because a restart on Babbage takes the Kubernetes API down.
- **Reboots:** the daily run never reboots a node, so a new kernel waits for one (`ops-reboot.yml`). After 3 days of waiting, the `NodeRebootRequired` alert says so in Discord (`terraform/08-prometheus-grafana`).

Just this part, on every node:

```bash
ansible-playbook -i inventory/hosts.ini site.yml --tags auto_updates --ask-vault-pass
```

What a node would install tonight, and what it did last time:

```bash
sudo unattended-upgrade --dry-run --debug
less /var/log/unattended-upgrades/unattended-upgrades.log
```

## Rex

Every node runs a [Rex](https://www.superlogical.com/rex/docs/linux/installation) server as the login user, started at boot. It joins the tailnet as its own device, `rex-<node>`, so it still answers when the node's own Tailscale is stuck. SSH works too (`ssh://cyrus@<node>`), and both reach the same sessions.

- **Who gets in:** over Tailscale, only the tailnet user who owns the device. Nothing listens on the LAN.
- **Adding a node to the apps:** `https://rex-<node>.neon-cosmological.ts.net`
- **SSH only:** set `rex_tailscale: false` in that node's `host_vars`, then run `rex server tailscale logout` on it if it had already joined.

```bash
ansible-playbook -i inventory/hosts.ini site.yml --tags rex --ask-vault-pass
```

Ansible never restarts Rex, because that ends every program running in it. A new version, or a changed start option, waits for the next reboot or for:

```bash
systemctl --user daemon-reload && systemctl --user restart rex.service
```

The comments in the packaged units explain the rest: `systemctl --user cat rex.socket rex.service`.

## Storage drives

`/mnt/storage` exists on every node, but only some nodes put a drive there:

- **Babbage:** its 1TB drive is at `/mnt/storage` and holds Longhorn's data. There's no room for a third drive.
- **Turing:** 8TB at `/mnt/media` and 4TB at `/mnt/backup`, through `storage_disks` (below). `/mnt/storage` is only a folder there.
- **Laptops:** a folder on the OS disk is fine. They hold no Longhorn data. Kabandha happens to have ~500GB mounted there.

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

### Mounting a drive by hand

The role formats a blank drive, mounts it and edits `fstab` for you. If you'd rather do it yourself, do it after `site.yml` and before `site-k3s.yml`, so that nothing writes to the folder before the drive is there.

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

Using UUID in fstab rather than the device name (`/dev/sdb`) is important — device names can change if drives are added or the boot order changes. UUID is stable.

## Compressed swap (zswap)

`roles/zswap` makes every node except Babbage compress memory it swaps out and keep it in RAM, and only use the swap file on disk once that fills up or RAM is still short. It works without a reboot, and doesn't touch GRUB.

```bash
ansible-playbook -i inventory/hosts.ini site.yml --tags zswap --ask-vault-pass
```

- **Not on Babbage:** its CPU has a faulty core, and on Ubuntu 24.04's kernel a compressed page that comes back wrong can crash the machine. Its `host_vars` has `zswap_enabled: false`, and the role keeps it off there.
- **Is it on?** `grep . /sys/module/zswap/parameters/*` on the node shows `enabled:Y`.
- **Is it doing anything?** `grep -i zswap /proc/meminfo`. `Zswapped` is how much memory was swapped out, and `Zswap` is the RAM it takes compressed. Both stay at 0 until the node swaps. For nodes in the cluster, Grafana has it as `node_memory_Zswap_bytes`.
- **Turn it off:** set `zswap_enabled: false` in that node's `host_vars` and run the command above. Until the next run or reboot, `echo N | sudo tee /sys/module/zswap/parameters/enabled` does the same. Pages already compressed stay there until they're needed.
- **It needs swap behind it.** The role doesn't create any; on a node without swap it says so and has no effect.
- **It doesn't help pods.** Kubernetes keeps them out of swap by default. It helps the OS, k3s and etcd.

Settings are in `roles/zswap/defaults/main.yml`.
## When Tailscale gets stuck

Tailscale can stay offline after the internet comes back, with its service still running, so systemd sees nothing wrong. `roles/tailscale` installs a check that runs every minute and restarts it. It waits until all of these hold:

- Tailscale has been offline for 3 checks in a row.
- Tailscale's server answered the node at each of those checks. During an internet outage it does nothing, and afterwards Tailscale gets a few minutes to reconnect by itself.
- The last restart was at least 15 minutes ago.

A restart can't fix an expired key. For that, the `TailscaleNeedsLogin` alert goes to Discord (`terraform/08-prometheus-grafana`).

What it did on a node, and what Tailscale was doing just before each restart (the last 10 are kept):

```bash
journalctl -u tailscale-watchdog
ls /var/log/tailscale-watchdog
```

To pause it on a node until the next `site.yml` run, `sudo systemctl disable --now tailscale-watchdog.timer`.

Just this role, on every node:

```bash
ansible-playbook -i inventory/hosts.ini site.yml --tags tailscale --ask-vault-pass
```

## site-k3s.yml — Layer 2 K3s Bootstrap

Run this after `site.yml` has completed on the nodes you're setting up **and** their data drives, if they have any, are mounted.

```bash
ansible-playbook -i inventory/hosts.ini site-k3s.yml --ask-vault-pass
# or
ansible-playbook -i inventory/hosts.ini site-k3s.yml --vault-password-file ~/.ansible_vault_pass
```

### What it does

Seven plays run in order. Which nodes they touch comes from the groups in `inventory/hosts.ini`:

1. **Primary control plane (Babbage):** writes `config.yaml`, installs k3s with embedded etcd at the pinned `k3s_version`, waits for Ready, reads the join token, installs `etcdctl`, and copies the kubeconfig to the machine you ran it from. It only upgrades an existing k3s with `-e k3s_allow_upgrade=true`; use `ops-k3s-upgrade.yml` for the whole cluster.
2. **Extra control-plane servers (`[k3s_control]`, empty for now):** joins each one as a server with its own etcd member, one at a time. Keep Babbage plus this group at an odd number.
3. **Workers (`[k3s_agents]`):** joins each one as an agent, one at a time. It refuses to install an agent newer than Babbage.
4. **Health check:** shows the nodes, and checks that every expected etcd member has started.
5. **Command line on servers (`k3s_cli`, `gitops_clone`):** the flux CLI, `~/.kube/config`, and the clone described above.
6. **Registry access on every node (`k3s_registry`):** lets k3s pull from the in-cluster registry. A change restarts k3s on that node.
7. **Graceful shutdown on every node (`k3s_graceful_shutdown`):** stops pods in order before a node powers off. A change restarts k3s on that node.

**A changed `config.yaml` doesn't take effect by itself.** Plays 1 to 3 write the file but only restart k3s when they install or upgrade it. If the run warns that a restart is needed, run `sudo systemctl restart k3s` on that node (`k3s-agent` on a worker).

Plays 5 to 7 can run alone with `--tags k3s_cli`, `k3s_registry` or `k3s_graceful_shutdown`. While Babbage is the only server, restarting k3s there takes the Kubernetes API down for a short while; running pods stay up.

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

Layer 3 onward is Terraform, then Flux. The [root README](../README.md#terraform) has the modules in order and says which ones not to apply. On a rebuilt cluster, restore the SealedSecrets key before Flux starts (`terraform/04-sealed-secrets/README.md`), or none of the sealed Secrets can be opened.
