# tesserae-mcp

Lets Claude design [Tesserae](../tesserae/README.md) screens from a chat, through
the same Cloudflare portal as [claude-mcp](../claude-mcp/README.md).

MCP (Model Context Protocol) is how Claude gets tools. Tesserae's MCP bridge
normally runs on the computer the agent is on and talks to it over stdin/stdout.
This runs the same bridge in a pod and serves it over HTTP.

**It can change things**, unlike the two read-only servers in `claude-mcp`. That's
why it has its own folder, namespace and password.

| Claude can | Claude can't |
|---|---|
| list widgets and screens, draw a preview | change Tesserae's settings or password |
| make, edit and delete freeform dashboards | pair or remove a screen |
| send one to the X4, set schedules and rotations | read calendar addresses (it gets calendar names only) |
| **read what a widget shows, event titles included** | generate paid images; use native screens |

`serve.py` lists every tool by name, so an upgrade can't add one unnoticed. You
can switch more off in the Cloudflare portal, for example the `delete_*` ones.

## Pieces

| Piece | Why |
|---|---|
| `requirements.in`, `requirements.lock` | the bridge (PyPI `tesserae-mcp`), and everything it needs with fingerprints |
| init container | installs exactly those files into a scratch volume. There's no published image for the bridge |
| `serve.py` | serves the bridge over HTTP, limits the tools, answers only to `mcp-tesserae.dawnfire.casa` |
| Ingress and basic auth | the hostname also works on your home network, so it needs its own password |
| NetworkPolicy | only Traefik can connect, so nothing in the cluster can skip the password |

The pod needs PyPI each time it starts. If PyPI is down then, this waits;
Tesserae and the X4 don't notice.

## Setting it up

Steps 1 and 2 come before the merge, on this PR's branch.

### 1. Make a token in Tesserae

On Tesserae's **Agent** page, make a token named `cluster`. Save it to Bitwarden.
Treat it like the admin password: the bridge offers only the tools above, but the
token itself also allows installing widgets, which are code.

### 2. Seal the two Secrets

From the repo root, on the branch `feat/tesserae-mcp`:

```sh
umask 077

read -rs TESSERAE_TOKEN      # paste the token from step 1, then Enter
kubectl create secret generic tesserae-mcp-token -n tesserae-mcp \
  --from-literal=token="$TESSERAE_TOKEN" \
  --dry-run=client -o yaml | kubeseal -o yaml > apps/tesserae-mcp/token.sealed.yaml

MCP_PASS=$(openssl rand -hex 24); echo "$MCP_PASS"     # save to Bitwarden NOW
htpasswd -nbB claude "$MCP_PASS" > /tmp/users
kubectl create secret generic tesserae-mcp-basic-auth -n tesserae-mcp \
  --from-file=users=/tmp/users \
  --dry-run=client -o yaml | kubeseal -o yaml > apps/tesserae-mcp/basic-auth.sealed.yaml
rm /tmp/users
unset TESSERAE_TOKEN MCP_PASS
```

Uncomment the two `*.sealed.yaml` lines in `kustomization.yaml`, commit, push,
and merge. Then `kubectl -n tesserae-mcp get pods` should reach `1/1 Running`
within a minute or two.

### 3. Cloudflare

This is "Adding another server to the portal" in
[claude-mcp's README](../claude-mcp/README.md), with these values. Do them in this
order: a routed hostname with no Access app in front is open to anyone who has
the password.

1. **Access app for the hostname.** Zero Trust → Access → Applications, type
   self-hosted, `mcp-tesserae.dawnfire.casa`. One policy: Service Auth, for the
   `claude-mcp-portal` service token. Copy the app's AUD tag.
2. **Tunnel rule.** In `/etc/cloudflared/config.yml` on Babbage, copy the
   `mcp-k8s.dawnfire.casa` rule and put it above the catch-all rule. Change
   `hostname` and `originServerName` to `mcp-tesserae.dawnfire.casa`, and the AUD
   tag to the one you just copied. Then:

   ```sh
   sudo systemctl restart cloudflared
   cloudflared tunnel route dns nextcloud mcp-tesserae.dawnfire.casa
   ```

   (`nextcloud` is the tunnel's old name.)
3. **Test from outside**, before the portal is involved:

   ```sh
   URL=https://mcp-tesserae.dawnfire.casa/mcp
   DOH="--doh-url https://1.1.1.1/dns-query"
   read -rs CF_ID; read -rs CF_SECRET; read -rs MCP_PASS   # one paste + Enter each
   CF=(-H "CF-Access-Client-Id: $CF_ID" -H "CF-Access-Client-Secret: $CF_SECRET")
   INIT='{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"test","version":"1"}}}'
   HDR=(-H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream')

   curl -si ${=DOH} $URL "${HDR[@]}" -d "$INIT" | head -1                                    # expect 403
   curl -si ${=DOH} $URL "${CF[@]}" "${HDR[@]}" -d "$INIT" | head -1                         # expect 401
   curl -s  ${=DOH} $URL "${CF[@]}" "${HDR[@]}" -u "claude:$MCP_PASS" -d "$INIT" | head -c 300   # expect "serverInfo":{"name":"tesserae"
   ```

   (`${=DOH}` is zsh, the Mac's shell. In bash, write `$DOH`.)
4. **Register it, give it its own `mcp`-type Access app, and add it to the
   portal:** pieces 2, 3 and 4 of that recipe. The server's own `Authorization`
   header is `Basic ` followed by the output of
   `printf 'claude:%s' "$MCP_PASS" | base64`.

Then start a new chat. If the Tesserae tools aren't there, reconnect the
connector.

## Upgrading the bridge

Tesserae's Agent page says when the bridge is out of date. Change the version in
`requirements.in`, then, in this folder:

```sh
uv pip compile requirements.in --generate-hashes --only-binary :all: \
  --python-version 3.13 --python-platform x86_64-manylinux_2_28 \
  --no-header -o requirements.lock
```

Renovate doesn't touch the lock file; it does bump the Python image. The pod's
first log line says which tools are on, which are off, and which names in
`serve.py` no longer exist.

## If it doesn't work

| You see | It means |
|---|---|
| pod stuck in `CreateContainerConfigError` | a Secret is missing: step 2 |
| `Init:Error` | the install failed: `kubectl -n tesserae-mcp logs deploy/tesserae-mcp -c install` |
| 404 from Traefik | the basic-auth Secret is missing, so Traefik won't serve the route |
| 421 `Invalid Host header` | something changed the Host header; `serve.py` accepts one name |
| 403 `Invalid Origin header` | the caller sent a browser's Origin header, which `serve.py` refuses |
| tools answer "unauthorized" | Tesserae refused the token: make a new one and seal it again |
