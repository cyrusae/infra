locals {
  helm_values = yamlencode({
    grafana = {
      adminPassword = var.grafana_admin_password
      persistence = {
        enabled          = true
        storageClassName = var.grafana_storage_class
        size             = var.grafana_storage_size
      }
      ingress = {
        enabled           = true
        ingressClassName  = "traefik"
        hosts             = [var.grafana_hostname]
        tls = [
          {
            secretName = "grafana-tls"
            hosts      = [var.grafana_hostname]
          }
        ]
        annotations = {
          "cert-manager.io/cluster-issuer" = var.cert_issuer
        }
      }

      # Exemplars: a metric sample that carries the trace_id of a request
      # behind it shows a "View trace" link that opens that trace in Tempo.
      sidecar = {
        datasources = {
          exemplarTraceIdDestinations = {
            datasourceUid    = "tempo"
            traceIdLabelName = "trace_id"
            urlDisplayLabel  = "View trace"
          }
        }
      }

      # Loki and Tempo, provisioned next to the chart's own Prometheus
      # (uid "prometheus") and Alertmanager datasources. Fixed uids let each
      # one link to the others. Provisioned datasources are read-only in the
      # Grafana UI; change them here.
      additionalDataSources = [
        {
          name   = "Loki"
          uid    = "loki"
          type   = "loki"
          access = "proxy"
          url    = "http://loki.monitoring.svc.cluster.local:3100"
          jsonData = {
            # Alloy stores trace_id as structured metadata on each log line
            # (09-loki). This turns it into a link to the trace in Tempo.
            derivedFields = [
              {
                name            = "TraceID"
                matcherType     = "label"
                matcherRegex    = "trace_id"
                # Grafana reads this as ${__value.raw} (the matched trace id).
                # Provisioning expands $VARS from the environment, so the
                # file needs $${...}; the join keeps Terraform from treating
                # either form as its own interpolation.
                url             = join("", ["$$", "{__value.raw}"])
                datasourceUid   = "tempo"
                urlDisplayLabel = "View trace"
              }
            ]
          }
        },
        {
          name   = "Tempo"
          uid    = "tempo"
          type   = "tempo"
          access = "proxy"
          url    = "http://tempo.monitoring.svc.cluster.local:3200"
          jsonData = {
            # From a span, jump to the logs of the same pod around the same
            # time, filtered to lines that mention the trace id.
            tracesToLogsV2 = {
              datasourceUid      = "loki"
              spanStartTimeShift = "-5m"
              spanEndTimeShift   = "5m"
              filterByTraceID    = true
              tags = [
                { key = "k8s.namespace.name", value = "namespace" },
                { key = "k8s.pod.name", value = "pod" },
              ]
            }
            lokiSearch = {
              datasourceUid = "loki"
            }
            # Service map and span-rate links need Tempo's metrics generator,
            # which isn't on yet.
          }
        },
      ]
    }

    # k3s runs the scheduler, controller manager and kube-proxy inside the k3s
    # server process, listening on localhost only, so Prometheus can't scrape
    # them and the chart's "...Down" alerts fire falsely. Stop scraping them
    # and drop their rules.
    kubeScheduler         = { enabled = false }
    kubeControllerManager = { enabled = false }
    kubeProxy             = { enabled = false }
    defaultRules = {
      rules = {
        kubeSchedulerAlerting  = false
        kubeSchedulerRecording = false
        kubeControllerManager  = false
        kubeProxy              = false
      }
      # homelab-rules has its own copy of this one (EtcdHighCommitDurations,
      # same threshold). Without this, one slow disk sends two alerts.
      disabled = {
        etcdHighCommitDurations = true
        # Same failure as AlertmanagerFailedToSendAlerts, which stays on. The
        # chart's critical copy is for several Alertmanagers; we run one.
        AlertmanagerClusterFailedToSendAlerts = true
      }
    }

    # The Healthchecks.io ping needs the internet, so every short drop set this
    # off. The rule looks back 15 minutes, so with 30m it takes about 15 to 20
    # minutes of failed sends (to Discord or Healthchecks.io) to fire.
    # "for" is quoted because a bare one starts a Terraform for expression.
    customRules = {
      AlertmanagerFailedToSendAlerts = { "for" = "30m" }
    }

    prometheus = {
      ingress = {
        enabled          = true
        ingressClassName = "traefik"
        hosts            = [var.prometheus_hostname]
        tls = [
          {
            secretName = "prometheus-tls"
            hosts      = [var.prometheus_hostname]
          }
        ]
        annotations = {
          "cert-manager.io/cluster-issuer" = var.cert_issuer
        }
      }

      # What the Longhorn and certificate alerts in alerts.tf read. The
      # monitors live here rather than in those modules' charts because the
      # ServiceMonitor type doesn't exist until this chart has been installed,
      # and on a rebuild those modules come first.
      additionalServiceMonitors = [
        {
          # longhorn-manager's NetworkPolicy only lets Prometheus in because
          # 01-longhorn sets networkPolicies.metricsScrapeSources.
          name              = "longhorn"
          selector          = { matchLabels = { app = "longhorn-manager" } }
          namespaceSelector = { matchNames = ["longhorn-system"] }
          endpoints         = [{ port = "manager" }]
        },
        {
          name = "cert-manager"
          selector = {
            matchLabels = {
              "app.kubernetes.io/name"      = "cert-manager"
              "app.kubernetes.io/component" = "controller"
            }
          }
          namespaceSelector = { matchNames = ["cert-manager"] }
          endpoints = [{
            port = "http-metrics"
            # Keep the certificate's own namespace. Otherwise every series
            # says namespace="cert-manager", where the scrape came from.
            honorLabels = true
          }]
        },
      ]

      prometheusSpec = {
        retention = var.prometheus_retention

        # etcd, on the servers in etcd_metrics_targets (variables.tf).
        # The chart's own kubeEtcd.endpoints can't do this on a cluster that is
        # already running: Kubernetes has made an empty Endpoints object with
        # the name the chart wants, and Helm refuses to take it over. The job
        # name must contain "etcd" for the chart's etcd alerts to match it.
        additionalScrapeConfigs = length(var.etcd_metrics_targets) == 0 ? [] : [{
          job_name       = "kube-etcd"
          static_configs = [{ targets = [for ip in var.etcd_metrics_targets : "${ip}:2381"] }]
        }]

        # OTLP intake (telemetry plan, gate G2). Alloy forwards OTLP metrics
        # to /api/v1/otlp/v1/metrics; Prometheus stores them like scraped ones.
        enableOTLPReceiver = true
        otlp = {
          # Copy these resource attributes onto every series as labels, so
          # queries can filter by namespace/deployment without joining
          # target_info. Keep this list short: each one is a label.
          promoteResourceAttributes = [
            "deployment.environment.name",
            "k8s.namespace.name",
            "k8s.deployment.name",
            "k8s.node.name",
          ]
        }
        # Pushed samples can arrive slightly late or out of order (batching,
        # retries). Accept up to 30 minutes of that instead of dropping them.
        tsdb = {
          outOfOrderTimeWindow = "30m"
        }
        # Keep exemplars (a trace_id attached to a metric sample) so Grafana
        # can jump from a latency spike to the trace once Tempo exists.
        enableFeatures = ["exemplar-storage"]

        storageSpec = {
          volumeClaimTemplate = {
            spec = {
              storageClassName = var.prometheus_storage_class
              resources = {
                requests = {
                  storage = var.prometheus_storage_size
                }
              }
            }
          }
        }
        thanos = merge(
          {
            baseImage = "quay.io/thanos/thanos"
            # renovate: datasource=docker depName=quay.io/thanos/thanos
            version   = "v0.41.0"
          },
          var.thanos_object_store_config != "" ? {
            objectStorageConfig = {
              secret = {
                name = "thanos-objstore-config"
                key  = "objstore.yml"
              }
            }
          } : {}
        )
      }
    }
  })
}