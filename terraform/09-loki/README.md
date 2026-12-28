# loki

Deploys Loki (log storage) and Alloy (the collector that feeds it).

**Apply order:** Layer 4, step 2. After `../08-prometheus-grafana/`.  
**Namespace:** Deploys into the `monitoring` namespace, which `08-prometheus-grafana` creates.

---

## What runs

**Loki** runs in **SingleBinary** (monolithic) mode: one pod handles ingestion, storage, and querying. That fits a homelab. The other modes are for much higher log volumes.

**Alloy** runs as a **DaemonSet**, one pod per node. It replaced Promtail, which reached end of life in March 2026. It does two jobs:

- **Pod logs.** It finds every pod through the Kubernetes API, reads its logs, and sends them to Loki labelled with `namespace`, `pod`, `container` and `app`. For apps that log JSON, it also stores `trace_id` and `level` beside each line, so `{app="x"} | trace_id="..."` works.
- **Telemetry from our own apps.** Apps send OTLP (OpenTelemetry's format) to `alloy.monitoring.svc.cluster.local`, port 4317 (gRPC) or 4318 (HTTP). Alloy forwards metrics to Prometheus and traces to Tempo. The app side is in `components/otel/README.md`. OTLP logs aren't accepted: apps log to stdout, which the first job already covers.

Node logs (`/var/log/syslog`) are off by default; see `collect_node_logs`.

---

## Apply

```bash
terraform init -backend-config=../backend.hcl   # first time in a fresh clone; copy ../backend.hcl.example
terraform plan
terraform apply
```

Verify:

```bash
kubectl get pods -n monitoring -l app.kubernetes.io/name=loki
kubectl get pods -n monitoring -l app.kubernetes.io/name=alloy
# One loki-0 pod (plus a loki-canary pod per node), and one alloy pod per node
```

---

## Grafana Datasource

`08-prometheus-grafana/values.tf` sets up the Loki datasource (uid `loki`), with links from a log line to its trace in Tempo. It's read-only in the Grafana UI, so change it there. If it's missing, apply that module rather than adding one by hand.

---

## Storage

Loki uses `longhorn-bulk` (single replica) by default. Losing logs to a disk failure is acceptable, so durability here trades off for efficiency. Adjust `storage_class` if you want more redundancy.

Default retention: 31 days (`744h`). Adjust `retention_period` to taste.

---

## Variables

| Variable | Default | Description |
| ---------- | --------- | ------------- |
| `chart_version` | `9.3.3` | Loki Helm chart version (from `grafana-community`, where the chart moved in March 2026) |
| `alloy_chart_version` | `1.6.2` | Alloy Helm chart version |
| `namespace` | `monitoring` | Deployment namespace (must already exist) |
| `storage_class` | `longhorn-bulk` | Storage class for Loki PVC |
| `storage_size` | `10Gi` | Loki PVC size |
| `retention_period` | `744h` | Log retention (31 days) |
| `collect_node_logs` | `false` | Also collect `/var/log/syslog` from each node |
| `delete_request_store` | `filesystem` | Where Loki keeps its delete requests, needed for retention |
| `kubeconfig_path` | `~/.kube/config` | Path to kubeconfig |
| `kubeconfig_context` | `""` | kubeconfig context (empty = current) |
