# otel component

The telemetry contract for apps that are our own code. Upstream apps (GROBID, Calibre) don't use it: their logs reach Loki anyway and the generic alerts cover them.

## Using it

In the app's `kustomization.yaml`:

```yaml
components:
  - ../../components/otel
```

In the app's Deployment, on the container:

```yaml
envFrom:
  - configMapRef:
      name: otel-env
```

List `otel-env` first if the container has other `envFrom` sources, so the app's own ConfigMap can override a value. A plain `env:` entry always wins over `envFrom`.

If the Deployment references `otel-env` and the kustomization forgets the component, the pod fails to start with `CreateContainerConfigError`. That is on purpose.

## What it sets

| Variable | Value |
|---|---|
| `OTEL_EXPORTER_OTLP_ENDPOINT` | `http://alloy.monitoring.svc.cluster.local:4318` |
| `OTEL_EXPORTER_OTLP_PROTOCOL` | `http/protobuf` |
| `OTEL_RESOURCE_ATTRIBUTES` | `deployment.environment.name=prod` |
| `OTEL_TRACES_SAMPLER` | `parentbased_always_on` |

Kustomize adds a hash of the contents to the ConfigMap's name and rewrites the reference in the Deployment, so changing a value here rolls every app that includes it. Kustomizations with `prune: false` (xteiro) keep the old ConfigMap; delete it by hand.

## What the app's image sets

- `OTEL_SERVICE_NAME`. Prometheus turns it into the `job` label.
- `OTEL_LOGS_EXPORTER=none`, and JSON logs on stdout with `level`, `trace_id` and `span_id`. Alloy already tails stdout into Loki; logs over OTLP would store every line twice.
- An entrypoint that starts the SDK. For Python: the `opentelemetry-distro` and `opentelemetry-exporter-otlp-proto-http` packages, and `opentelemetry-instrument` in front of the command.

xteiro (`apps/xteiro`, and `docs/DEPLOY.md` in its repo) is the worked example.

## Done means

An app of ours has launched on Flux when it:

1. includes this component and reads `otel-env`,
2. sets a service name,
3. has at least one alert rule of its own (copy `prometheusrule.example.yaml`),
4. and someone has looked at one of its traces in Grafana.

## Dev copies

Skaffold deploys from the app's own repo and doesn't use this component. Those manifests set the same variables with `deployment.environment.name=dev`.
