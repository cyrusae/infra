# claude-mcp

Two read-only MCP servers that let Claude look at the cluster:

| Server | Image | Sees | Can't |
|---|---|---|---|
| `k8s-mcp` | `ghcr.io/containers/kubernetes-mcp-server` | pods, pod logs, events, workloads, Flux, cert-manager, Longhorn, Prometheus rules | Secrets, ConfigMaps, exec, port-forward, any write |
| `grafana-mcp` | `grafana/mcp-grafana` | dashboards, PromQL and LogQL queries through Grafana, alert rules | any write (Viewer role and `--disable-write`) |

Every server has two locks: its own read-only setting, and credentials that
can't write even if that setting fails (the `claude-readonly` ClusterRole, a
Grafana Viewer service account).

**Status (Dec 15, 2026):** running. The Flux Kustomization
(`clusters/babbage/claude-mcp.yaml`) is resumed, both Secrets are sealed, and
both hostnames answer through the Cloudflare tunnel with Access in front.

## Setting it up from scratch

Do these in order. Resuming the Kustomization before the Secrets exist leaves
both pods waiting on missing Secrets until they arrive (harmless, and it
recovers on its own, but noisy).

1. Check that monitoring is healthy again (Grafana answers at
   `kube-prometheus-stack-grafana.monitoring`).
2. Back up the SealedSecrets sealing key (runbook step 2). Nothing below can
   be sealed safely until then.
3. In Grafana, create a service account with the **Viewer** role and a token
   for it.
4. Make each credential in its own step, **save it to Bitwarden before
   sealing**, then seal. The Cloudflare portal needs both values later, and
   once sealed they're hard or impossible to get back (see below).

   ```sh
   umask 077

   # grafana-mcp's caller token (the portal sends it as a Bearer token)
   SERVER_TOKEN=$(openssl rand -hex 32); echo "$SERVER_TOKEN"   # save to Bitwarden NOW
   read -s GRAFANA_SA_TOKEN                                     # paste the Viewer token from step 3
   kubectl create secret generic grafana-mcp-credentials -n claude-mcp \
     --from-literal=grafana-token="$GRAFANA_SA_TOKEN" \
     --from-literal=server-token="$SERVER_TOKEN" \
     --dry-run=client -o yaml | kubeseal -o yaml > apps/claude-mcp/grafana-mcp-credentials.sealed.yaml

   # k8s-mcp's basic-auth password (Traefik checks it; user "claude")
   K8S_PASS=$(openssl rand -hex 24); echo "$K8S_PASS"           # save to Bitwarden NOW
   htpasswd -nbB claude "$K8S_PASS" > /tmp/users
   kubectl create secret generic k8s-mcp-basic-auth -n claude-mcp \
     --from-file=users=/tmp/users \
     --dry-run=client -o yaml | kubeseal -o yaml > apps/claude-mcp/k8s-mcp-basic-auth.sealed.yaml
   rm /tmp/users

   unset SERVER_TOKEN GRAFANA_SA_TOKEN K8S_PASS
   ```

   The `echo` lines put the values in terminal scrollback, not shell history
   (history records only the `$(openssl …)`).

   If a value was lost:

   - **`server-token`** can be read back, since the Secret stores it as-is:
     `kubectl -n claude-mcp get secret grafana-mcp-credentials -o jsonpath='{.data.server-token}' | base64 -d`
   - **The basic-auth password can't.** The Secret holds only its bcrypt hash.
     Rerun the `K8S_PASS` block, commit the new sealed file, and update the
     portal. Traefik watches Secrets, so no restart is needed.

5. List both sealed files in `kustomization.yaml` under `resources:`, at the
   **same two-space indent** as the other entries. A one-space slip makes the
   file unparseable and Flux applies nothing from this directory.
6. Set `suspend: false` in `clusters/babbage/claude-mcp.yaml`, commit, push.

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

### Gotchas from the first setup (Dec 15, 2026)

- The tunnel is the locally-managed one on Babbage (`/etc/cloudflared/config.yml`,
  tunnel named `nextcloud` for historical reasons). Each hostname's rule needs
  `originServerName` set to that hostname and an `access:` block with
  `required: true`, `teamName: dawnfire`, and **that hostname's own** AUD tag.
- **Restart cloudflared after editing the config.**
  `cloudflared tunnel ingress rule <url>` reads the file, not the running
  process, so it can look right while the service still runs the old rules.
  The symptom is an empty-bodied 404 from Cloudflare after Access lets you in.
- Access apps first, DNS routes second: a routed hostname with no Access app
  in front is open to anyone.
- Test from outside with `curl --doh-url https://1.1.1.1/dns-query …`. Without
  it, Pi-hole's wildcard sends the request straight to Traefik and skips
  Cloudflare. Three requests per host: no token (expect 403 from Access),
  service token only (expect 401 from the server or Traefik), service token
  plus the server credential (expect an MCP `initialize` result).

Verified Dec 15: Access passes the upstream `Authorization` header through.
Still unverified: that claude.ai's connector OAuth works end to end with the
portal.

## What's left out on purpose

- `helm` toolset: Helm stores release data in Secrets.
- `config` toolset: kubeconfig tools.
- ConfigMaps: often hold config that's as sensitive as a Secret.
- Writes of any kind. A tool that acts belongs behind its own lock in its own
  server, not here.
