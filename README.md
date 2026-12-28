# infra

> Go big and stay home.

Ansible/Terraform/Flux/k3s infrastructure.

## Ansible

- TODO: Update Ansible file tree. This is the right gerneral idea though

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
    │   └── templates/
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
    │       └── k3s-config.yaml.j2   # cluster-init, node-ip, tls-san, disable traefik + servicelb
    │
    └── k3s_secondary/
        ├── tasks/main.yml            # join cluster using token from primary hostvars
        └── templates/
            └── k3s-config.yaml.j2   # server, token, node-ip, tls-san, disable traefik + servicelb
```

To use Ansible:

```bash
uv tool install --with-executables-from ansible-core,ansible-lint,ansible-navigator,molecule ansible-dev-tools
```

## Terraform

```bash
infrastructure/
└── terraform/
    │
    ├── _template/                  # Copy these when starting a new module
    │   ├── providers.tf
    │   └── variables.common.tf
    │
    │   # ── Layer 3: Core ──────────────────────────────────────────────
    │
    ├── longhorn/
    │   ├── main.tf
    │   ├── variables.tf
    │   ├── outputs.tf
    │   ├── providers.tf
    │   ├── .gitignore
    │   └── README.md
    │
    ├── storage-classes/
    │   ├── main.tf
    │   ├── variables.tf
    │   ├── outputs.tf
    │   ├── providers.tf
    │   ├── .gitignore
    │   └── README.md
    │
    ├── metallb/
    │   ├── main.tf
    │   ├── variables.tf
    │   ├── outputs.tf
    │   ├── providers.tf
    │   ├── .gitignore
    │   └── README.md
    │
    ├── cert-manager/
    │   ├── main.tf
    │   ├── variables.tf
    │   ├── outputs.tf
    │   ├── providers.tf
    │   ├── .gitignore
    │   └── README.md
    │
    ├── traefik/
    │   ├── main.tf
    │   ├── variables.tf
    │   ├── outputs.tf
    │   ├── providers.tf
    │   ├── .gitignore
    │   └── README.md
    |
    ├── nvidia-gpu/
    │   ├── main.tf
    │   ├── variables.tf
    │   ├── outputs.tf
    │   ├── providers.tf
    │   ├── .gitignore
    │   └── README.md
    |
    ├── sealed-secrets/
    │   ├── main.tf
    │   ├── variables.tf
    │   ├── outputs.tf
    │   ├── providers.tf
    │   ├── .gitignore
    │   └── README.md
    │
    │   # ── Layer 4: Monitoring ────────────────────────────────────────
    │
    ├── prometheus-grafana/
    │   ├── main.tf
    │   ├── variables.tf
    │   ├── outputs.tf
    │   ├── providers.tf
    │   ├── .gitignore
    │   └── README.md
    │
    ├── loki/
    │   ├── main.tf
    │   ├── variables.tf
    │   ├── outputs.tf
    │   ├── providers.tf
    │   ├── .gitignore
    │   └── README.md
    │
    │   # ── Layer 5: Services ──────────────────────────────────────────
    │
    ├── pihole/
    │   ├── main.tf
    │   ├── variables.tf
    │   ├── outputs.tf
    │   ├── providers.tf
    │   ├── .gitignore
    │   └── README.md
    │
    ├── registry/
    │   ├── main.tf
    │   ├── variables.tf
    │   ├── outputs.tf
    │   ├── providers.tf
    │   ├── .gitignore
    │   └── README.md
    │
    ├── homepage/
    │   ├── main.tf
    │   ├── variables.tf
    │   ├── outputs.tf
    │   ├── providers.tf
    │   ├── .gitignore
    │   └── README.md
    │
    ├── nextcloud/
    │   ├── main.tf
    │   ├── variables.tf
    │   ├── outputs.tf
    │   ├── providers.tf
    │   ├── .gitignore
    │   └── README.md
    │
    └── dashboards/
        ├── main.tf
        ├── variables.tf
        ├── outputs.tf
        ├── providers.tf
        ├── .gitignore
        └── README.md
```
