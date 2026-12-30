# dot

Dot, a personal agent who lives on Discord. Source: the `dot` repo, under `poc/`.

She runs Claude Code with permission checks off and reads what strangers write, so
she's split in two. A hostile page that takes over her shell should find nothing
worth having there.

| Pod | Has | Can reach |
|---|---|---|
| `dot-gateway` | Discord, Bluesky and GitHub credentials; her memory; her tools | DNS, web ports on the public internet, rtfc, the workbench |
| `dot-workbench` | her shell, Python, Claude Code and its login | the gateway's tools and web proxy, and Blender. Nothing else, not even DNS |
| `dot-blender`, off | Blender and a GPU, no passwords | nothing |

The proxy lets the workbench open the sites in `web.allowed_sites` (`config.yaml` in
the dot repo) and sites approved through rtfc.

**What this doesn't stop:** her shell can read the Claude login, since Claude Code
needs it there. And she can post in public, so a page could still try to talk her
into saying something.

## Pieces

| Piece | Why |
|---|---|
| Two Deployments, 1 replica each, `Recreate` | a second gateway would answer everything twice |
| `dot-state` PVC | a checkout of the dot repo, plus logs. Memory is pushed to GitHub every ten minutes |
| `dot-obsidian` PVC | a copy of an Obsidian vault, and the login that downloads it |
| `dot-workbench` PVC | her home folder and Claude Code's transcripts |
| `dot-studio` PVC | pictures and video she has finished |
| `dot-blender` Deployment and Service, `blender/` | renders her Blender scenes: "Blender" below |
| `dot-studio` Service and Ingress | `studio.dawnfire.casa`, a gallery of them |
| NetworkPolicies | the wall between the two pods, and around both |
| `dot-logs-dump` CronJob and the `dot-dumps` PVC | a nightly copy of her logs |
| Reloader annotation | secrets are read at startup |
| `PrometheusRule` | a pod that should be up and isn't, or a missed dump. Failed turns she reports herself, on Discord |

| Secret | Keys | Read by |
|---|---|---|
| `dot-gateway` | `DISCORD_TOKEN`, `BSKY_HANDLE`, `BSKY_APP_PASSWORD`, `GEMINI_API_KEY`, `RTFC_TOKEN`, `RTFC_TAP_TOKEN` | gateway |
| `dot-runner` | `DOT_RUNNER_TOKEN` | both |
| `dot-tools` | `DOT_TOOLS_TOKEN` | both |
| `dot-claude` | `CLAUDE_CODE_OAUTH_TOKEN` | workbench |
| `dot-claude-api`, optional | `DOT_ANTHROPIC_API_KEY` | workbench |
| `dot-git` | `key` (deploy key), `url` | gateway |
| `dot-assistant`, optional | `NOTION_TOKEN`, `TODOIST_TOKEN` | gateway |
| `dot-dawnfire`, optional | `DOT_ZOTERO_AUTH`, `DOT_GRAFANA_AUTH` | gateway |
| `dot-search`, optional | `DOT_CORPUS_TOKEN` | gateway, search |

## Releasing a new version

From `poc/` in the dot repo, on Ariel:

```sh
TAG=$(git rev-parse --short HEAD)
for part in gateway workbench obsidian search; do
  docker buildx build --builder babbage --platform linux/amd64 --target $part \
    -t registry.dawnfire.casa/dot-$part:$TAG --push .
done
```

Then set all four `newTag`s in `kustomization.yaml` to `$TAG` and merge. Changes to her
prompt, settings, schedule or vault need none of this: they reach her within ten minutes
of being merged to the dot repo's `main`. (Settings in `config.yaml` other than the
website shortlist wait for the next restart.)

## First start

Both Deployments land with `replicas: 0` and the nightly dump paused, so merging
starts nothing.

Before any of it, the dot repo's `main` must have the code these images are built
from: the gateway clones `main` for her prompt and settings.

1. **Build the images** (above) and set the tags. Done for the first start: `4014cc1`.
2. **Seal the secrets.** From the infra repo root. Nothing is printed or saved.

   ```sh
   umask 077
   seal() { kubeseal --format yaml > apps/dot/$1.sealed.yaml; }

   # A Claude login that lasts a year. It opens a browser and prints a token.
   claude setup-token
   read -rs T && printf '%s' "$T" | kubectl create secret generic dot-claude -n dot \
     --from-file=CLAUDE_CODE_OAUTH_TOKEN=/dev/stdin --dry-run=client -o yaml | seal dot-claude; unset T

   # Tokens the two pods use with each other.
   kubectl create secret generic dot-runner -n dot \
     --from-literal=DOT_RUNNER_TOKEN=$(openssl rand -hex 32) --dry-run=client -o yaml | seal dot-runner
   kubectl create secret generic dot-tools -n dot \
     --from-literal=DOT_TOOLS_TOKEN=$(openssl rand -hex 32) --dry-run=client -o yaml | seal dot-tools

   # What's in poc/.env, plus the two rtfc tokens. Keep this shell open for step 3.
   RTFC_TOKEN=$(openssl rand -hex 32); RTFC_TAP_TOKEN=$(openssl rand -hex 32)
   { grep -E '^(DISCORD_TOKEN|BSKY_HANDLE|BSKY_APP_PASSWORD|GEMINI_API_KEY)=' ../dot/poc/.env | tr -d "\"'"
     echo "RTFC_TOKEN=$RTFC_TOKEN"; echo "RTFC_TAP_TOKEN=$RTFC_TAP_TOKEN"
   } | kubectl create secret generic dot-gateway -n dot --from-env-file=/dev/stdin --dry-run=client -o yaml | seal dot-gateway

   # A key that can push to the dot repo and nothing else.
   K=$(mktemp -d) && ssh-keygen -q -t ed25519 -N '' -C dot-homelab -f $K/key
   gh repo deploy-key add $K/key.pub --repo <owner>/<dot repo> --title dot-homelab --allow-write
   kubectl create secret generic dot-git -n dot --from-file=key=$K/key \
     --from-literal=url=ssh://git@ssh.github.com:443/<owner>/<dot repo>.git \
     --dry-run=client -o yaml | seal dot-git
   rm -r $K
   ```

   Uncomment the five lines in `kustomization.yaml`.
3. **Make Dot an rtfc caller:** "Adding a caller" in [`../rtfc/README.md`](../rtfc/README.md).
   The name is `dot`, `tap_url` is `http://dot-gateway.dot.svc:8000/approvals/taps`, and
   the tokens are the two from step 2. Its NetworkPolicy already lets this namespace in.
4. **Merge.** Flux makes the volumes and secrets. Check: `kubectl -n dot get pvc,secret`.
5. **Stop the copy on the Mac** if it's running, then bring its logs over. They're her
   journal and message history, and git doesn't have them.

   ```sh
   flux suspend kustomization dot        # or Flux sets replicas back to 0 while you work
   kubectl -n dot scale deploy/dot-gateway --replicas=1     # first start clones the repo
   kubectl -n dot rollout status deploy/dot-gateway
   cd ../dot/poc && COPYFILE_DISABLE=1 tar --no-mac-metadata -cf - logs \
     | kubectl -n dot exec -i deploy/dot-gateway -c coordinator -- tar xf - -C /state/repo/poc
   kubectl -n dot rollout restart deploy/dot-gateway
   ```

   Do this straight away: until the logs arrive, she's awake without them.
6. **Start the workbench:** `kubectl -n dot scale deploy/dot-workbench --replicas=1`.
   Once she answers, set `replicas: 1` for both in git and
   `suspend: false` in `backup.yaml`, merge, and
   `flux resume kustomization dot`.
7. **Check the wall** before trusting it. All three should fail:

   ```sh
   W="kubectl -n dot exec deploy/dot-workbench --"
   $W curl -sS -m 5 https://example.com                       # refused by the proxy
   $W curl -sS -m 5 --noproxy '*' https://1.1.1.1             # no way around it
   $W curl -sS -m 5 --noproxy '*' http://192.168.4.1          # no home network
   ```

## Notion, Todoist and Obsidian

Each works once it's connected, in any order. Until then her tools say so.

**Notion.** At https://www.notion.so/profile/integrations make an internal integration
with **Read content** and **Insert content** and nothing else, so Notion itself refuses
edits. Then, in its access settings, pick the pages she should have. Sharing a page
shares everything under it.

**Todoist.** Copy the API token from Settings → Integrations → Developer. It can do
anything your account can. Only her tools hold it to reading and adding, so it must
never go in the workbench.

```sh
read -rs N; read -rs T        # paste each, then Enter
printf 'NOTION_TOKEN=%s\nTODOIST_TOKEN=%s\n' "$N" "$T" \
  | kubectl create secret generic dot-assistant -n dot --from-env-file=/dev/stdin --dry-run=client -o yaml \
  | kubeseal --format yaml > apps/dot/dot-assistant.sealed.yaml; unset N T
```

Uncomment it in `kustomization.yaml` and merge. Reloader restarts the gateway.

**Obsidian.** Needs an Obsidian Sync subscription. Once the gateway is running:

```sh
O="kubectl -n dot exec -it deploy/dot-gateway -c obsidian --"
$O ob login                                     # email, password, 2FA code
$O ob sync-list-remote                          # the vault's name
$O ob sync-setup --path /obsidian/vault --vault "<name>" --device-name dot-homelab
kubectl -n dot logs deploy/dot-gateway -c obsidian -f     # starts within a minute
```

It downloads and never uploads: `obsidian-sync.sh` in the dot repo sets that before
every sync. The client is in beta, so check the first sync against the app. Its login is
to the whole Obsidian account; it stays on this volume, out of reach of her tools.

## Zotero, Grafana and the cluster

The gateway goes straight to the servers behind the Dawnfire portal, whose own login
needs a person. She gets the reading tools listed in `dawnfire.py` in the dot repo and no
others: nothing that adds to Zotero, and no logs, since those hold other apps' text.
Kubernetes needs no login from here. For the other two, reuse the tokens that exist:

```sh
Z=$(kubectl -n zotero-mcp get secret zotero-mcp -o jsonpath='{.data.auth-token}' | base64 -d)
G=$(kubectl -n claude-mcp get secret grafana-mcp-credentials -o jsonpath='{.data.server-token}' | base64 -d)
printf 'DOT_ZOTERO_AUTH=Bearer %s\nDOT_GRAFANA_AUTH=Bearer %s\n' "$Z" "$G" \
  | kubectl create secret generic dot-dawnfire -n dot --from-env-file=/dev/stdin --dry-run=client -o yaml \
  | kubeseal --format yaml > apps/dot/dot-dawnfire.sealed.yaml; unset Z G
```

GROBID (`read_paper`) needs nothing.

## Search by meaning

Off until there's a machine for it that isn't Babbage; the Deployment refuses to run
there. It wants about 1 GB of memory and some CPU while indexing. It covers her vault,
conversations, journal and the Obsidian copy, and runs up to twenty minutes behind.

```sh
kubectl create secret generic dot-search -n dot \
  --from-literal=DOT_CORPUS_TOKEN=$(openssl rand -hex 32) --dry-run=client -o yaml \
  | kubeseal --format yaml > apps/dot/dot-search.sealed.yaml
```

Uncomment it in `kustomization.yaml`, set `replicas: 1` in `search.yaml`, merge, then
watch the first index: `kubectl -n dot logs deploy/dot-search -c indexer -f`. If the node
has no Longhorn disk of its own the volume is reached over the network, which is fine.

## Blender

Off until a node other than Babbage offers a GPU. Turing is the one it's meant for. The
Deployment refuses to run on Babbage: its GTX 1080 would do, but scenes are prepared on
the CPU, and long heavy CPU work is what its fault doesn't take.

She writes a scene as a Python script and sends it from her shell:

```sh
python /opt/blender/render.py scene.py texture.png -o out     # prints a job id, waits 10 minutes
python /opt/blender/render.py --id 571f0a4b -o out            # picks it up later, in another turn too
```

The script runs in the `dot-blender` pod, one at a time, and what it leaves in `out/`
comes back to the workbench. From there it's like anything else she makes: she looks at
it, and `keep_piece` saves it to the gallery. Results wait for two days, or until ten
newer renders have finished or the pod restarts.

**If the GPU isn't usable, the render fails and says so.** Blender would otherwise use
the CPU without a word.

**What it adds to the risk:** her scripts talk to NVIDIA's driver on the node, so a hole
in the driver would be a way out of the pod, onto the machine that will hold the
backups. Keep that driver patched; `site.yml` is the only thing that updates it.

### Switching it on

1. **Check the driver.** On Turing, `nvidia-smi` should list the card, and
   `ls /usr/share/nvidia/nvoptix.bin` should find the file OptiX needs. If k3s was
   already running when the driver and toolkit went in, restart it (`k3s-agent`).
2. **Give the GPU to the cluster.** In `ansible/inventory/host_vars/turing.yml`, add
   `nvidia.com/gpu.present: "true"` to `k3s_node_labels` and run `site-k3s.yml`. Apply
   `terraform/07-nvidia-gpu`. Then this should say 8, which is shares of the one card:

   ```sh
   kubectl get node turing -o jsonpath='{.status.allocatable.nvidia\.com/gpu}'
   ```
3. **Build the image**, from the infra repo. It takes about 600 MB in the registry and
   2 GB on Turing, and only changes with Blender's version:

   ```sh
   docker buildx build --builder babbage --platform linux/amd64 \
     -t registry.dawnfire.casa/dot-blender:5.2.6 --push apps/dot/blender
   ```
4. **Set `replicas: 1`** in `blender.yaml` and merge.
5. **Try it without her:**

   ```sh
   kubectl -n dot exec -i deploy/dot-workbench -- sh -c 'cd /tmp && cat > t.py && python /opt/blender/render.py t.py' <<'EOF'
   import bpy, os
   s = bpy.context.scene
   s.render.engine = "CYCLES"
   s.render.filepath = os.path.abspath("out/cycles.png")
   bpy.ops.render.render(write_still=True)
   s.render.engine = "BLENDER_EEVEE"
   s.render.filepath = os.path.abspath("out/eevee.png")
   bpy.ops.render.render(write_still=True)
   EOF
   kubectl -n dot exec deploy/dot-blender -- sh -c 'head -1 /jobs/*/log'    # Rendering on OPTIX
   ```

   The first render is slow while OptiX compiles for the card. `CUDA` instead of `OPTIX`
   works too, only slower.
6. **Tell her about it:** a paragraph in `poc/prompt/env.md` in the dot repo.

**A newer Blender:** change the version in `blender/Dockerfile`, build with that tag, and
set it in `blender.yaml`. Each one is another 600 MB in the registry, so not every patch is worth it.
5.2 is a long-term release, supported until July 2028.

## Approving her code changes

She sends changes with `propose_change`. The card shows which files, warns if any of them
are part of what keeps her contained, and has the whole diff in its thread. **Merge it**
commits to the dot repo's `main`; it doesn't run until you release a new version. The test
result on the card is her word for it. GitHub runs the tests again on `main`, so look
there before releasing.

## Her model, and paying for the API instead

These are in `config.yaml` in the dot repo, under `harness`. A change on `main` reaches her
within ten minutes, with no restart or new image.

- `models`: one each for `conversation`, `reflection` and `background` turns. `opus`,
  `sonnet`, or a full name.
- `pause_scheduled_at`: how much of the plan's 5-hour or weekly limit may be used before
  scheduled jobs wait. She shares both limits with you. If the plan runs out altogether,
  messages wait too, and she says until when.
- `backend`: `subscription` uses the Claude plan. `api` bills each token to an API key,
  which has to exist first. **Give that key a workspace of its own with a monthly spend
  limit:** her shell can read it, as it can the login. `api_turn_limit_usd` also stops any
  one turn that gets too expensive.

```sh
read -rs K && printf '%s' "$K" | kubectl create secret generic dot-claude-api -n dot \
  --from-file=DOT_ANTHROPIC_API_KEY=/dev/stdin --dry-run=client -o yaml \
  | kubeseal --format yaml > apps/dot/dot-claude-api.sealed.yaml; unset K
```

What her turns would have cost on the API, by month and model (Claude Code's estimate):

```sh
kubectl -n dot exec deploy/dot-gateway -c coordinator -- cat /state/repo/poc/logs/events.jsonl \
  | jq -rs 'map(select(.usd_at_api_prices)) | group_by([.timestamp[:7], .model])[]
      | "\(.[0].timestamp[:7]) \(.[0].model): \(length) turns, $\(map(.usd_at_api_prices) | add | round)"'
```

## The gallery

`https://studio.dawnfire.casa` shows every piece she has kept, with its code. It's also how
files over Discord's 20 MB get to you: she sends the link. There's no login. The name
points at a home address, so it opens only at home or over Tailscale. **Keep it out of the
Cloudflare tunnel,** or give it a login first.

It runs in the gateway pod because a volume can only be mounted on one node, but it sees
only the studio folder, read-only.

## Where she runs, and where her data is

Both pods prefer a node without the `dawnfire.casa/storage` label, so once a laptop has
joined they move there at their next restart. Until then it's Babbage. Her volumes stay on
the storage nodes and are reached over the network.

- **Wire the laptop first.** If its connection drops, her disks drop with it.
- **To keep a laptop free of her,** cordon it, or name a node in `nodeSelector`.
- **To move a volume's data to Turing:** in the Longhorn UI set the volume to 2 replicas,
  wait until both are healthy, delete the one on Babbage, and set it back to 1. She can
  stay up while it happens.

## Backups

| What | Where | How often |
|---|---|---|
| blocks, vault, schedule | GitHub, off this machine. Dot sends a DM if it fails three times running | every ten minutes |
| logs: journal, messages, turn history | the `dot-dumps` volume, newest 7 kept | nightly at 3:45 |
| finished pictures and video | nowhere. The code for each is in the vault, on GitHub | |
| the workbench's home folder | nowhere. Losing it costs open conversations and her code experiments | |

**The dumps are on the same disk as the logs** until one of these exists. Both should
need little or nothing here:

- **The nightly Google Drive copy (VolSync, planned):** point it at `dot-dumps`. Those
  files hold private conversations, so the copy should be encrypted.
- **Longhorn backups:** once on, all of her volumes are in its `default` group. Take `dot-studio` out if it gets big. That's
  fine for them, unlike belt's: they hold plain files, not a running database.

Until then, now and then:

```sh
kubectl -n dot exec deploy/dot-gateway -c coordinator -- tar czf - -C /state/repo/poc logs \
  > dot-logs-$(date +%Y%m%d).tar.gz
```

## If it doesn't work

| You see | It means |
|---|---|
| `CreateContainerConfigError` | a secret is missing: step 2 |
| `checkout` fails with `Permission denied (publickey)` | the deploy key isn't on the repo |
| Dot DMs that she can't log in | the Claude token ran out: reseal `dot-claude` |
| Dot DMs "couldn't reach the workbench" | `kubectl -n dot get pods`; the workbench is down |
| "I ran into an issue" on every message | `kubectl -n dot logs deploy/dot-gateway -c coordinator` |
| rtfc cards say the tap wasn't delivered | the tap token differs between `dot-gateway` and `rtfc-tokens`, or a NetworkPolicy |
| "The render pod isn't answering" | `dot-blender` is at 0 replicas, or Pending: no node but Babbage offers `nvidia.com/gpu` |
| "Blender can't see a GPU" | the pod started without the card: `kubectl -n dot exec deploy/dot-blender -- nvidia-smi` |
| her shell can't open an approved **page** | expected: the proxy only sees sites. `fetch_url` can |
