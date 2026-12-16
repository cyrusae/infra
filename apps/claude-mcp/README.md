# claude-mcp

Two read-only MCP servers that let Claude look at the cluster:

| Server | Image | Sees | Can't |
|---|---|---|---|
| `k8s-mcp` | `ghcr.io/containers/kubernetes-mcp-server` | pods, pod logs, events, workloads, Flux, cert-manager, Longhorn, Prometheus rules | Secrets, ConfigMaps, exec, port-forward, any write |
| `grafana-mcp` | `grafana/mcp-grafana` | dashboards, PromQL and LogQL queries through Grafana, alert rules | any write (Viewer role and `--disable-write`) |

Every server has two locks: its own read-only setting, and credentials that
can't write even if that setting fails (the `claude-readonly` ClusterRole, a
Grafana Viewer service account).

**The Flux Kustomization (`clusters/babbage/claude-mcp.yaml`) is suspended.**
Merging this changes nothing in the cluster.

## Before resuming

1. Check that monitoring is healthy again (Grafana answers at
   `kube-prometheus-stack-grafana.monitoring`).
2. Back up the SealedSecrets sealing key (runbook step 2). Nothing below can
   be sealed safely until then.
3. In Grafana, create a service account with the **Viewer** role and a token
   for it.
4. Make the two Secrets, seal them, commit the sealed files and list them in
   `kustomization.yaml`:

   ```sh
   # grafana-mcp: Grafana token + a random caller token
   kubectl create secret generic grafana-mcp-credentials -n claude-mcp \
     --from-literal=grafana-token='<viewer SA token>' \
     --from-literal=server-token="$(openssl rand -hex 32)" \
     --dry-run=client -o yaml | kubeseal -o yaml > apps/claude-mcp/grafana-mcp-credentials.sealed.yaml

   # k8s-mcp: htpasswd line for Traefik basic auth
   htpasswd -nbB claude "$(openssl rand -hex 24)" > /tmp/users   # keep the password for the portal
   kubectl create secret generic k8s-mcp-basic-auth -n claude-mcp \
     --from-file=users=/tmp/users \
     --dry-run=client -o yaml | kubeseal -o yaml > apps/claude-mcp/k8s-mcp-basic-auth.sealed.yaml
   rm /tmp/users
   ```

   Keep the caller token and the basic-auth password somewhere safe; the
   Cloudflare portal needs them.
5. Set `suspend: false` in `clusters/babbage/claude-mcp.yaml`.

## Cloudflare side (by hand, not in this repo)

- Tunnel routes for `mcp-grafana.dawnfire.casa` and `mcp-k8s.dawnfire.casa` to
  Traefik, with Access required.
- One self-hosted Access application per hostname, each with a Service Auth
  policy for one service token. No other policy, so a browser can't get in.
- An MCP server portal at `mcp.dawnfire.casa` with both upstreams:
  - `mcp-grafana`: upstream auth "bearer" with the caller token from step 4,
    plus the service-token headers.
  - `mcp-k8s`: an `Authorization: Basic ...` header with the step 4 password,
    plus the service-token headers.
  - The portal's own Access policy allows only Cyrus, by one-time PIN.

Still unverified: that Access passes the upstream `Authorization` header
through, and that claude.ai's connector OAuth works end to end with the portal.
Test both before relying on them.

## What's left out on purpose

- `helm` toolset: Helm stores release data in Secrets.
- `config` toolset: kubeconfig tools.
- ConfigMaps: often hold config that's as sensitive as a Secret.
- Writes of any kind. A tool that acts belongs behind its own lock in its own
  server, not here.
