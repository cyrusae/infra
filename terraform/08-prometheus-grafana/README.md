# prometheus-grafana

Deploys the kube-prometheus-stack via Helm: Prometheus, Grafana, Alertmanager, node exporters, and kube-state-metrics. It also sets up Grafana's Loki and Tempo datasources.

**Apply order:** Layer 4, step 1. After all Layer 3 modules (longhorn, storage-classes, metallb, cert-manager, traefik).  
**Principle:** Monitoring before services. This stack must be healthy before any Layer 5 services are deployed.

---

## Secrets

Three secrets required at apply time — never committed to git. `terraform/secrets.env.example` has a line for each; copy it to `secrets.env` (gitignored) and fill it in:

| Variable | What it is |
| --- | --- |
| `TF_VAR_grafana_admin_password` | Grafana's admin password |
| `TF_VAR_discord_webhook_url` | Where alerts go. In Discord: Server Settings → Integrations → Webhooks → New Webhook |
| `TF_VAR_healthchecks_ping_url` | A Healthchecks.io ping URL. Alertmanager pings it every couple of minutes, so Healthchecks.io can tell you when monitoring itself is down |

---

## Apply

```bash
source ../secrets.env
terraform init -backend-config=../backend.hcl   # first time in a fresh clone; copy ../backend.hcl.example
terraform plan
terraform apply
```

Large chart — allow up to 10 minutes on first install. Verify:

```bash
kubectl get pods -n monitoring
kubectl get ingress -n monitoring
```

---

## Cert Issuer

`cert_issuer` defaults to `letsencrypt-prod`. On a rebuilt cluster, try staging first so a mistake doesn't use up Let's Encrypt's rate limits, then apply again without the flag:

```bash
terraform apply -var="cert_issuer=letsencrypt-staging"
```

---

## Thanos Sidecar

A Thanos sidecar runs alongside Prometheus from day one. With no object store configured it operates in **no-op mode** — the StoreAPI is available but no blocks are uploaded anywhere. This costs almost nothing (one extra container) and means zero reinstall work when Garage is ready.

> **Dec 21, 2026: not planned for now.** Garage is coming, on Turing's host, but the storage plan gives it no `thanos` bucket, so the sidecar stays in no-op mode. The steps below still work if that changes. See Notion: Homelab > Storage.

**When Garage is ready**, activate block uploads:

```bash
# Write objstore config (see main.tf comments for Garage example)
cat > /tmp/objstore.yml << EOF
type: S3
config:
  bucket: thanos
  endpoint: garage.dawnfire.casa:3900
  access_key: YOUR_KEY
  secret_key: YOUR_SECRET
EOF

export TF_VAR_thanos_object_store_config="$(cat /tmp/objstore.yml)"
terraform apply
```

Terraform will create the `thanos-objstore-config` secret and the sidecar will begin uploading 2-hour TSDB blocks to Garage. Historical data already on disk will be uploaded retroactively.

---

## Default Alert Rules

The kube-prometheus-stack ships with rules covering:

- Node memory/CPU/disk pressure
- Pod crash-looping and OOMKill
- PVC capacity warnings
- Kubernetes API server health

The rules for the scheduler, controller manager and kube-proxy are turned off in `values.tf`: k3s runs those inside its own process, where Prometheus can't reach them.

## Custom Homelab Rules

Additional rules defined in this module:

| Alert | Condition | Severity | Has data? |
| ------- | ----------- | ---------- | ---------- |
| `PiholeDown` | Pi-hole deployment has 0 replicas for 2m | critical | Yes |
| `LonghornVolumeActualSpaceUsedWarning` | Longhorn volume >80% full for 5m | warning | **No** |
| `LonghornVolumeDegraded` | Longhorn volume robustness degraded for 5m | warning | **No** |
| `CertExpiringIn14Days` | cert-manager cert expiring <14 days for 1h | warning | **No** |
| `EtcdHighCommitDurations` | etcd p99 commit latency >250ms for 10m | warning | **No** |

> **Four of these five can't fire (checked Dec 28, 2026).** Prometheus doesn't scrape Longhorn, cert-manager or etcd, so their metrics don't exist here and the rules have nothing to compare. Until that's set up, check those by hand: volumes in the Longhorn UI, certificates with `kubectl get certificates -A`.

Once it has data, the etcd latency rule is tuned below the default kube-prometheus-stack threshold — it was an early indicator of the Feb 2026 cascade and worth catching sooner in a homelab context.

---

## Upgrading

kube-prometheus-stack upgrades sometimes require CRD updates before the Helm upgrade. Check release notes before bumping `chart_version`. If CRDs are out of sync:

```bash
# Check the chart's CRD directory and apply manually if needed
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts && helm repo update
helm show crds prometheus-community/kube-prometheus-stack --version <new-version> \
  | kubectl apply --server-side --force-conflicts -f -
terraform apply
```

---

## Reboot alert

`NodeRebootRequired` fires when a node has waited more than 3 days for a reboot, and repeats every 3 days instead of twice a day. The rule and the node-exporter setting it needs are in `node-updates.tf`.

The number comes from the node itself: `site.yml` installs a timer that writes `/var/lib/node_exporter/textfile_collector/reboot_required.prom`. So **run `site.yml` on every node in the cluster before applying this**. A node without that folder sets off `NodeTextFileCollectorScrapeError` instead.

To check it, paste this into Prometheus. Every node should show, with 1 if it's waiting for a reboot:

```promql
node_reboot_required
```

---

## Variables

| Variable | Default | Description |
| ---------- | --------- | ------------- |
| `chart_version` | `82.0.2` | kube-prometheus-stack chart version |
| `namespace` | `monitoring` | Deployment namespace |
| `grafana_hostname` | `grafana.dawnfire.casa` | Grafana ingress hostname |
| `prometheus_hostname` | `prometheus.dawnfire.casa` | Prometheus ingress hostname |
| `grafana_admin_password` | *(required)* | Grafana admin password |
| `discord_webhook_url` | *(required)* | Discord webhook for Alertmanager |
| `healthchecks_ping_url` | *(required)* | Healthchecks.io ping URL for the Watchdog alert |
| `cert_issuer` | `letsencrypt-prod` | cert-manager ClusterIssuer name |
| `grafana_storage_class` | `longhorn-duplicate` | Storage class for Grafana PVC |
| `prometheus_storage_class` | `longhorn-duplicate` | Storage class for Prometheus PVC |
| `prometheus_retention` | `30d` | Prometheus data retention |
| `prometheus_storage_size` | `20Gi` | Prometheus PVC size |
| `grafana_storage_size` | `2Gi` | Grafana PVC size |
| `thanos_sidecar_enabled` | `true` | Not used by the module; the sidecar is always on |
| `thanos_object_store_config` | `""` | Thanos objstore YAML — empty = no-op mode |
| `kubeconfig_path` | `~/.kube/config` | Path to kubeconfig |
| `kubeconfig_context` | `""` | kubeconfig context (empty = current) |
