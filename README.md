# infra

> Go big and stay home.

Ansible/Terraform/Flux/k3s infrastructure.

## The map

Three tools, split by what they touch. **Ansible** sets up the machines, **Terraform** installs the cluster's foundations, and **Flux** runs everything newer by watching this repo.

| Folder | What belongs in it | What applies it |
| --- | --- | --- |
| [`ansible/`](#ansible) | Anything on the machines themselves: packages, disks, network, k3s | You, with `ansible-playbook` |
| [`terraform/`](#terraform) | Cluster foundations, one numbered module each | You, with `terraform apply` in that module |
| [`clusters/`](#clusters) | What Flux should run: one small file per folder in `apps/` or `infrastructure/` | Flux, from `main` |
| [`infrastructure/`](#infrastructure) | Cluster plumbing that other workloads rely on: operators, controllers, storage, secrets | Flux |
| [`apps/`](#apps) | Services that a person, a device or another service uses | Flux |
| [`components/`](#components) | Shared pieces that apps include, never deployed alone | Flux, through the app that includes them |
| [`files/`](#files) | The catchall: "I need this for a thing" | Nothing |

How they fit together:

- **They stack.** Ansible is layers 1 (OS) and 2 (k3s). Terraform is layers 3 (core), 4 (monitoring) and 5 (services). Flux runs on top.
- **New cluster things go in Flux.** Terraform came first, and its modules move to Flux over time. A module that has moved keeps its folder for a while, so [check before applying an old one](#in-the-repo-but-not-running).
- **A folder in `apps/` or `infrastructure/` does nothing by itself.** Flux ignores it until a file in `clusters/babbage/` points at it.
- **One service can span folders.** Longhorn is installed by `terraform/01-longhorn`, and its web UI is exposed by `infrastructure/longhorn-ui`.
- **Secrets are committed only when encrypted:** `*.sealed.yaml` for the cluster, `vault.yml` for Ansible. The `*.example` files show which values you need to supply.
- **The Cloudflare tunnel isn't managed from here.** It was set up by hand on Babbage. See "Cloudflare side" in [`apps/claude-mcp/README.md`](apps/claude-mcp/README.md).

The trees below stop at folders on purpose. For what's inside one, read its own README or the comments at the top of its main file. If a tree disagrees with the repo, the repo is right.

## Ansible

```bash
ansible/
├── site.yml              # Layer 1: base OS (run first)
├── site-k3s.yml          # Layer 2: k3s (run second)
├── site-recon.yml        # read-only hardware report for each node
├── ops-*.yml             # procedures: reboot, upgrade k3s, test an etcd restore
│
├── inventory/            # which machines exist, their groups, and per-machine settings (host_vars/)
├── group_vars/all/       # settings and pinned versions for every machine, plus the encrypted vault
├── recon/                # saved reports from site-recon.yml
├── scripts/              # drift check (would site.yml change anything?) and its weekly timer
├── tasks/                # steps shared by the k3s roles: node labels, Longhorn disks, local-path folders
│
└── roles/
    │   # ── site.yml: every node ─────────────────────────────────
    ├── common/                 # packages, command-line tools, dotfiles, time sync
    ├── storage/                # mounts data drives; only formats a blank drive you've named
    ├── zswap/                  # compresses swapped-out memory in RAM before using the disk (off on Babbage)
    ├── network/                # stable DHCP identity, public DNS
    ├── display/                # auto-login user for the attached screen
    ├── tailscale/              # joins the tailnet; subnet routes and exit node where set
    ├── rex/                    # Rex terminal server, on the tailnet as rex-<node>
    │
    │   # ── site.yml: some nodes ─────────────────────────────────
    ├── laptop/                 # no sleep, ignore the lid, Wi-Fi off once wired
    ├── desktop/                # NVIDIA driver and container runtime
    ├── display_btop/           # shows btop on the attached screen (desktops)
    ├── display_kiosk/          # shows a web page full-screen (the [kiosk] group)
    ├── babbage_quirks/         # works around Babbage's faulty CPU core
    ├── postgres_state/         # Postgres on Babbage for Terraform's state, outside the cluster
    ├── buildkit_host/          # AppArmor profile that infrastructure/buildkit needs
    │
    │   # ── site-k3s.yml ─────────────────────────────────────────
    ├── k3s_primary/            # first control-plane node, etcd checks and snapshots
    ├── k3s_secondary/          # extra control-plane nodes
    ├── k3s_agent/              # worker nodes
    ├── k3s_cli/                # flux and kubectl for the login user on control-plane nodes
    ├── gitops_clone/           # a clone of this repo on control-plane nodes, updated at login
    ├── k3s_registry/           # lets nodes pull from the in-cluster registry
    ├── k3s_graceful_shutdown/  # stops pods in order before a node powers off
    │
    │   # ── ops-*.yml ────────────────────────────────────────────
    └── k3s_maintenance/        # drain, uncordon and health checks
```

To use Ansible:

```bash
uv tool install --with-executables-from ansible-core,ansible-lint,ansible-navigator,molecule ansible-dev-tools
```

Run order, usage and storage setup are in [`ansible/README.md`](ansible/README.md).

## Terraform

Numbers are roughly the apply order. Every module has its own README and its own state.

```bash
terraform/
├── _template/               # copy this to start a new module
│
│   # ── Layer 3: Core ────────────────────────────────────────────
├── 01-longhorn/             # replicated storage
├── 02-storage-classes/      # storage tiers, by number of copies
├── 03-metallb/              # LAN addresses for services
├── 04-sealed-secrets/       # moved to infrastructure/sealed-secrets
├── 05-cert-manager/         # TLS certificates from Let's Encrypt
├── 06-traefik/              # ingress
├── 07-nvidia-gpu/           # shares the GPU between pods
│
│   # ── Layer 4: Monitoring ──────────────────────────────────────
├── 08-prometheus-grafana/   # metrics, dashboards, alerts
├── 09-loki/                 # logs, and Alloy to collect them
│
│   # ── Layer 5: Services ────────────────────────────────────────
├── 10-pihole/               # DNS and ad blocking for the house
├── 11-registry/             # private container registry
├── 12-homepage/             # start page that lists the services
├── 13-nextcloud/            # torn down
├── 14-dashboards/           # bedroom TV pages; needs a rework before it's deployed
├── 15-grobid/               # moved to apps/grobid
└── 16-ollama/               # local LLM server
```

Beside the modules, `UPGRADES.md` has the order for chart upgrades and `seal-secrets.sh` seals the Secrets that Terraform used to create. `tf-inventory.sh`, at the top of the repo, lists every resource the modules declare.

## Flux

### clusters

```bash
clusters/
└── babbage/                 # the cluster, named after its first control-plane node
    ├── flux-system/         # Flux itself, generated by flux bootstrap; don't edit by hand
    └── <name>.yaml          # one per folder below: its path, what it waits for, whether Flux may delete
```

### infrastructure

```bash
infrastructure/
├── adopted-secrets/         # sealed Secrets for modules that are still in Terraform
├── app-builds/              # turns a push to an app's repo into an image
├── image-updates/           # commits that image's tag to this repo, which deploys it
├── buildkit/                # builds container images on the cluster
├── cnpg/                    # CloudNativePG, the operator that runs Postgres
├── coredns-custom/          # extra DNS rules for pods
├── local-path/              # storage on one node's disk, for data that can be fetched again
├── longhorn-ui/             # Longhorn's web UI, behind the tinyauth login
├── reloader/                # restarts a workload when its Secret or ConfigMap changes
├── sealed-secrets/          # decrypts the *.sealed.yaml files
├── tekton/                  # Tekton, which runs the builds in app-builds
└── tempo/                   # stores traces
```

### apps

```bash
apps/
├── belt/                    # sends model API requests after a person approves; includes its database
├── calibre-web/             # ebook library
├── claude-mcp/              # read-only view of the cluster and Grafana for Claude
├── grobid/                  # turns PDFs of papers into structured text
├── ocrmypdf/                # makes scanned PDFs searchable
├── rtfc/                    # Discord bot for approval requests
├── tesserae/                # draws pictures and dashboards for e-ink screens
├── tinyauth/                # login page for web UIs that have none
├── xteiro/                  # sends Zotero papers to an e-reader and syncs highlights back
└── zotero-mcp/              # lets Claude search and add to a Zotero library
```

### components

```bash
components/
└── otel/                    # telemetry settings for our own apps; upstream apps don't need it
```

## Files

Convenience scripts and odds and ends. Nothing deploys from here.

```bash
files/
├── caligula.pub             # iPhone's public SSH key
└── scripts/                 # small helpers to run by hand
```

## In the repo but not running

Checked against the cluster on Dec 28, 2026. This is the part of the page that goes stale fastest.

| Folder | Why | Apply it? |
| --- | --- | --- |
| `terraform/04-sealed-secrets` | Flux owns it now | No, and don't destroy it either |
| `terraform/15-grobid` | Flux owns it now | No |
| `terraform/13-nextcloud` | Torn down in December 2026 | Not unless you want Nextcloud back |
| `terraform/14-dashboards` | Its README says not to deploy it yet | No |
| `terraform/16-ollama` | Its namespace exists, but no server is running | Read its README first |
| `infrastructure/local-path` | Suspended until k3s's built-in copy is removed | Follow the steps in its README |
