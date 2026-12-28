# nextcloud

> **Torn down in December 2026.** Nothing here is running, and applying this module would start a new, empty Nextcloud. The rest of this file is for reading if you ever want it back.

Deploys Nextcloud with PostgreSQL at `nextcloud.dawnfire.casa`.

**Apply order:** Layer 5, step 4. After `../12-homepage/`.  
**Storage:** `longhorn-critical` (3 replicas) for both data and database. Only two nodes are planned to hold Longhorn data, so the third copy has nowhere to go; see `../02-storage-classes/README.md`.

---

## First Deploy

```bash
export TF_VAR_nextcloud_admin_password="..."
export TF_VAR_nextcloud_db_password="..."
export TF_VAR_nextcloud_db_root_password="..."
terraform init -backend-config=../backend.hcl   # first time in a fresh clone; copy ../backend.hcl.example
terraform plan
terraform apply
```

Nextcloud takes 2–3 minutes on first boot to initialize the database schema. The liveness probe has a generous `initial_delay_seconds = 240` to account for this. If the pod is still not ready after 5 minutes, check logs:

```bash
kubectl logs -n nextcloud -l app=nextcloud --follow
```

---

## Restoring from Backup

**This module can't restore a backup yet.** It has a `nextcloud_restore_from_backup` variable that was meant to create the volumes without starting Nextcloud, but nothing in `main.tf` reads it. An apply starts Nextcloud straight away on empty volumes.

To restore, first make the two Deployments and the CronJob in `main.tf` depend on that variable. Then create the volumes, restore the `nextcloud-data` and `nextcloud-db` backups in the Longhorn UI, and start the pods.

---

## CalDAV Setup

Nextcloud CalDAV is used by Cyrus (iOS) and Martin (Android via DAVx⁵).

**CalDAV server URL:**

```text
https://nextcloud.dawnfire.casa/remote.php/dav
```

**iOS (Settings → Calendar → Accounts → Add Account → Other → Add CalDAV):**

- Server: `nextcloud.dawnfire.casa`
- Username: your Nextcloud username
- Password: your Nextcloud password

**Android (DAVx⁵):**

- Base URL: `https://nextcloud.dawnfire.casa/remote.php/dav`
- Username + password as above

**Martin's Outlook friction:** Outlook on Android doesn't support CalDAV natively. DAVx⁵ + the system calendar app is the workaround — DAVx⁵ syncs Nextcloud to the Android calendar, which Outlook can optionally read.

---

## Cloudflare Tunnel (External Access)

The Cloudflare tunnel for external Nextcloud access is **not managed by this Terraform module**. It runs as a systemd service (`cloudflared`) on Babbage and is configured separately. The tunnel routes `nextcloud.dawnfire.casa` external traffic to the cluster without exposing any ports on the home router.

Internal access (local network + Tailscale) goes through Traefik Ingress as normal.

---

## Background Cron

A `CronJob` runs `cron.php` every 5 minutes. This is required for:

- CalDAV sync reliability
- File cleanup and versioning housekeeping  
- App update notifications

Without it, calendar sync degrades within hours. The cron job uses the same image and mounts the same data PVC as the main pod, so it always runs the right version.

---

## Variables

| Variable | Default | Description |
| ---------- | --------- | ------------- |
| `namespace` | `nextcloud` | Deployment namespace |
| `hostname` | `nextcloud.dawnfire.casa` | Ingress hostname |
| `cert_issuer` | `letsencrypt-prod` | cert-manager ClusterIssuer |
| `nextcloud_admin_password` | *(required)* | Admin account password |
| `nextcloud_db_password` | *(required)* | PostgreSQL Nextcloud user password |
| `nextcloud_db_root_password` | *(required)* | PostgreSQL superuser password |
| `nextcloud_data_storage_class` | `longhorn-critical` | Storage class for data PVC |
| `nextcloud_db_storage_class` | `longhorn-critical` | Storage class for database PVC |
| `nextcloud_data_storage_size` | `100Gi` | Data PVC size |
| `nextcloud_db_storage_size` | `5Gi` | Database PVC size |
| `nextcloud_restore_from_backup` | `false` | Does nothing (see "Restoring from Backup") |
| `kubeconfig_path` | `~/.kube/config` | Path to kubeconfig |
| `kubeconfig_context` | `""` | kubeconfig context (empty = current) |
