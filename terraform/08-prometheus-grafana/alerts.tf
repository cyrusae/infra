locals {
  alertmanager_values = yamlencode({
    alertmanager = {
      config = {
        global = {
          resolve_timeout = "5m"
        }
route = {
          group_by        = ["alertname", "namespace"]
          group_wait      = "30s"
          group_interval  = "5m"
          repeat_interval = "12h"
          receiver        = "discord"
          routes = [
            {
              matchers        = ["alertname = \"Watchdog\""]
              receiver        = "healthchecks"
              group_wait      = "0s"
              group_interval  = "1m"
              repeat_interval = "2m"
            },
            {
              # Not a real alert: it's the chart's switch for muting info-level
              # alerts (its inhibit_rules use it), and it goes off whenever one
              # is firing or even pending. It has to reach Alertmanager to work,
              # so drop it here rather than turning the rule off.
              matchers = ["alertname = \"InfoInhibitor\""]
              receiver = "null"
            },
            {
              # Not urgent, so not twice a day.
              matchers        = ["alertname = \"NodeRebootRequired\""]
              receiver        = "discord"
              repeat_interval = "72h"
            }
          ]
        }
        receivers = [
          { name = "null" },
          {
            name = "discord"
            discord_configs = [
              {
                webhook_url = var.discord_webhook_url
                title       = "{{ .CommonLabels.alertname }}"
                # Summary in bold, then every label (namespace, pod, job, instance...), then the description.
                message     = "{{ range .Alerts }}**{{ .Annotations.summary }}**\n{{ range .Labels.SortedPairs }}{{ .Name }}: `{{ .Value }}`\n{{ end }}{{ with .Annotations.description }}{{ . }}\n{{ end }}\n{{ end }}"
              }
            ]
          },
          {
            name = "healthchecks"
            webhook_configs = [
              {
                url           = var.healthchecks_ping_url
                send_resolved = false
              }
            ]
          }
        ]
      }
    }
  })

  custom_rules_values = yamlencode({
    additionalPrometheusRulesMap = {
      homelab-rules = {
        groups = [
          {
            name = "homelab.pihole"
            rules = [
              {
                alert  = "PiholeDown"
                expr   = "kube_deployment_status_replicas_available{namespace=\"pihole\",deployment=\"pihole\"} < 1"
                for    = "2m"
                labels = { severity = "critical" }
                annotations = {
                  summary     = "Pi-hole is down — household DNS failing"
                  description = "Pi-hole deployment has 0 available replicas for more than 2 minutes."
                }
              }
            ]
          },
          {
            name = "homelab.longhorn"
            rules = [
              {
                # How full the filesystem is, from the kubelet. Longhorn's own
                # longhorn_volume_actual_size_bytes answers a different
                # question: disk space taken on the node, which counts deleted
                # files until a trim, plus snapshots. On Dec 28 2026 it put
                # Pi-hole's volume at 87% (really 39%) and Prometheus's at
                # 153% (really 12%).
                alert  = "VolumeOver80PercentFull"
                expr   = "kubelet_volume_stats_used_bytes{job=\"kubelet\"} / kubelet_volume_stats_capacity_bytes{job=\"kubelet\"} > 0.80"
                for    = "5m"
                labels = { severity = "warning" }
                annotations = {
                  summary     = "Volume {{ $labels.persistentvolumeclaim }} is over 80% full"
                  description = "Volume {{ $labels.persistentvolumeclaim }} in namespace {{ $labels.namespace }} is {{ $value | humanizePercentage }} full."
                }
              },
              {
                # One series per state, with the value 1 on the current one.
                # (Older Longhorn versions had a single series where 2 meant
                # degraded.)
                alert  = "LonghornVolumeDegraded"
                expr   = "longhorn_volume_robustness{state=\"degraded\"} == 1"
                for    = "5m"
                labels = { severity = "warning" }
                annotations = {
                  summary     = "Longhorn volume {{ $labels.pvc }} is degraded"
                  description = "Volume {{ $labels.pvc }} in namespace {{ $labels.pvc_namespace }} ({{ $labels.volume }}) has fewer replicas than configured. Data is at risk."
                }
              }
            ]
          },
          {
            name = "homelab.certificates"
            rules = [
              {
                alert  = "CertExpiringIn14Days"
                expr   = "certmanager_certificate_expiration_timestamp_seconds - time() < 14 * 24 * 3600"
                for    = "1h"
                labels = { severity = "warning" }
                annotations = {
                  summary     = "Certificate {{ $labels.name }} expires in less than 14 days"
                  description = "Certificate {{ $labels.name }} in namespace {{ $labels.namespace }} is expiring soon. cert-manager should renew automatically — check if renewal is blocked."
                }
              }
            ]
          },
          {
            name = "homelab.etcd"
            rules = [
              {
                # etcd commit latency spiking is the early warning sign from the Feb 2026 cascade.
                # The chart has a rule with the same threshold, turned off in values.tf
                # (defaultRules.disabled) so this one doesn't arrive twice.
                # Reads the servers listed in etcd_metrics_targets (variables.tf).
                alert  = "EtcdHighCommitDurations"
                expr   = "histogram_quantile(0.99, rate(etcd_disk_backend_commit_duration_seconds_bucket[5m])) > 0.25"
                for    = "10m"
                labels = { severity = "warning" }
                annotations = {
                  summary     = "etcd commit latency elevated on {{ $labels.instance }}"
                  description = "etcd p99 commit duration is {{ $value }}s. This was an early indicator of the Feb 2026 cascade — investigate disk health on the affected node."
                }
              }
            ]
          }
        ]
      }
    }
  })
}