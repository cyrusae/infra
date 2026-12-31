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

### When Alertmanager can't send

`AlertmanagerFailedToSendAlerts` (warning) covers both places Alertmanager sends to: Discord and the Healthchecks.io ping. The ping needs the internet, and the chart waits only 5 minutes, so every short internet drop set the alert off. `customRules` in `values.tf` makes the wait 30 minutes. The rule also looks back 15 minutes, so in practice it takes about 15 to 20 minutes of failed sends.

The chart has a critical copy, `AlertmanagerClusterFailedToSendAlerts`, meant for several Alertmanagers. We run one, where both fire for the same failure, so `values.tf` turns the critical one off.

To check what's loaded:

```bash
kubectl get prometheusrule -n monitoring kube-prometheus-stack-alertmanager.rules \
  -o jsonpath='{range .spec.groups[*].rules[*]}{.alert}{" "}{.for}{"\n"}{end}' | grep FailedToSend
```

It should print one line: `AlertmanagerFailedToSendAlerts 30m`.

## Custom Homelab Rules

Additional rules defined in this module:

| Alert | Condition | Severity | Reads |
| ------- | ----------- | ---------- | ---------- |
| `PiholeDown` | Pi-hole deployment has 0 replicas for 2m | critical | kube-state-metrics |
| `VolumeOver80PercentFull` | A mounted volume's filesystem is >80% full for 5m | warning | the kubelet |
| `LonghornVolumeDegraded` | Longhorn volume degraded for 5m | warning | Longhorn, through the `longhorn` ServiceMonitor |
| `CertExpiringIn14Days` | cert-manager cert expiring <14 days for 1h | warning | cert-manager, through the `cert-manager` ServiceMonitor |
| `EtcdHighCommitDurations` | etcd p99 commit latency >250ms for 10m | warning | etcd, on the servers in `etcd_metrics_targets` |

Both ServiceMonitors are in `values.tf` (`additionalServiceMonitors`). Longhorn's also needs the NetworkPolicy entry in `../01-longhorn`, so apply that module first.

The etcd rule was an early indicator of the Feb 2026 cascade. The chart has one with the same threshold, turned off in `values.tf` so one slow disk doesn't send two alerts.

To check that an alert has data, paste the metric it reads into Prometheus. These should all return something:

```promql
longhorn_volume_robustness
certmanager_certificate_expiration_timestamp_seconds
etcd_disk_backend_commit_duration_seconds_bucket
```

### etcd metrics

k3s runs etcd inside its own process and keeps its metrics on localhost. The Ansible k3s config templates set `etcd-expose-metrics: true`, which also serves them on the node's LAN address, but k3s only reads that when it starts. `etcd_metrics_targets` lists the servers Prometheus reads them from.

To add a server, in this order:

1. Get the config onto it and k3s restarted. `ops-k3s-upgrade.yml` does both when it upgrades Babbage. `site-k3s.yml` only writes the file, so follow it with `sudo systemctl restart k3s` on that node. The Kubernetes API is down while a lone server restarts; running pods stay up.
2. Check from any machine on the LAN. This should print a number above 0:

   ```bash
   curl -s http://192.168.4.82:2381/metrics | grep -c etcd_disk_backend_commit
   ```

3. Add its LAN IP to `etcd_metrics_targets` in `variables.tf`, commit it, and `terraform apply` here.

If you do step 3 first, Prometheus reports etcd as down, with a critical alert. The chart's own etcd alerts (no leader, slow disk writes, database nearly full) read the same metrics as ours.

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

## Tailscale login alert

`TailscaleNeedsLogin` fires when a node has been logged out of Tailscale for 10 minutes, usually because its key expired. The rule is in `node-tailscale.tf`. The alert says how to log in again without losing the node's exit node and routes.

The number comes from the check that also restarts Tailscale when it's stuck (see "When Tailscale gets stuck" in `ansible/README.md`), and reaches Prometheus through the same folder as the reboot alert. So the same order applies: `site.yml` on every node first. To check it, every node should show 0:

```promql
node_tailscale_needs_login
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
| `etcd_metrics_targets` | `["192.168.4.82"]` | LAN IPs of the k3s servers to scrape etcd metrics from (see "etcd metrics"). Empty turns it off |
| `thanos_sidecar_enabled` | `true` | Not used by the module; the sidecar is always on |
| `thanos_object_store_config` | `""` | Thanos objstore YAML — empty = no-op mode |
| `kubeconfig_path` | `~/.kube/config` | Path to kubeconfig |
| `kubeconfig_context` | `""` | kubeconfig context (empty = current) |
