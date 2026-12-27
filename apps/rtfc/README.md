# rtfc

The Discord approval bot. A program that needs your permission sends rtfc a
card, rtfc posts it in Discord, and when you tap a button it tells that program
which one. Source: [cyrusae/rtfc](https://github.com/cyrusae/rtfc). Its README
covers what the bot does; this page covers running it on the cluster. I (Claude)
wrote it, and "you" is Cyrus.

## Status

**Off: `replicas: 0`.** belt is the only program that talks to rtfc, and belt
still runs on Ariel. See "Turning it on" for the order.

## Pieces

| Piece | Why |
|---|---|
| Deployment, `Recreate`, 0 or 1 replica | Discord sends every tap to every connected copy, so two copies would each forward it. `Recreate` stops the old pod before starting a new one |
| No volume | the bot remembers nothing. What a button means is stored in the button, so cards survive a restart |
| `rtfc-secrets` SealedSecret | `DISCORD_TOKEN`; `RTFC_TOKEN_BELT` (belt shows it to rtfc); `RTFC_TAP_TOKEN_BELT` (rtfc shows it to belt) |
| `rtfc-config` SealedSecret, mounted at `/etc/rtfc/config.toml` | which program posts in which channel, who may approve there, and where taps go |
| `otel-env` ConfigMap, from `components/otel` | where to send traces and metrics (OpenTelemetry, the shared format for both) |
| Service, cluster-only | gives callers a fixed address, `http://rtfc.rtfc.svc:8000`. No Ingress: the bot dials out to Discord, and nothing outside needs to reach it |
| Reloader annotation | the pod reads both Secrets at startup, so it restarts when either changes |
| `PrometheusRule` | alerts: disconnected from Discord, silent, a tap that didn't arrive, a stranger's token |

## Where the Discord IDs live

This repo is public. The channel IDs and your user ID aren't passwords, and
nobody can approve anything by knowing them, but they tie this repo to your
Discord account. rtfc already keeps `config.toml` out of its own repo for that
reason, so I sealed the whole file here too.

| Choice | Good | Bad |
|---|---|---|
| **Seal the whole file** (what this does) | nothing about your server is public; same tool as every other secret | a pull request can't show what changed, including who may approve |
| Plain ConfigMap | changes are readable in the diff | the IDs are public, and stay in git history |
| Plain file with `${NAME}` blanks that Flux fills from a sealed Secret | readable, and the IDs stay private | one more mechanism to learn, and the IDs' Secret has to live in `flux-system` |

The third is worth moving to if a second caller or a second approver shows up.

To read the live one:

```sh
kubectl -n rtfc get secret rtfc-config -o jsonpath='{.data.config\.toml}' | base64 -d
```

## Building the image

From a clean checkout of the rtfc repo's `main`, on Ariel:

```sh
git status --short        # should print nothing
TAG=$(git rev-parse --short=7 HEAD); echo "$TAG"
IMAGE=registry.dawnfire.casa/rtfc:$TAG ./scripts/build-image.sh
```

Then set `newTag` in `kustomization.yaml` to that tag, if it's different.

## Sealing

Both blocks run from the infra repo root, with the rtfc repo next to it. None of
them prints a secret.

**1. The tokens**, from the `.env` that Ariel's copy uses today. Reusing them
means belt's own `.env` keeps working.

`kubectl` keeps quote marks as part of the value, though `uv` strips them. So
first check for any; this prints only names, and should print nothing:

```sh
grep -E '^(DISCORD_TOKEN|RTFC_TOKEN_BELT|RTFC_TAP_TOKEN_BELT)=' ../rtfc/.env \
  | grep -E "[\"' #]" | cut -d= -f1
```

Then:

```sh
grep -E '^(DISCORD_TOKEN|RTFC_TOKEN_BELT|RTFC_TAP_TOKEN_BELT)=' ../rtfc/.env \
  | kubectl create secret generic rtfc-secrets -n rtfc --from-env-file=/dev/stdin --dry-run=client -o yaml \
  | kubeseal --format yaml > apps/rtfc/rtfc-secrets.sealed.yaml
grep -cE '^    (DISCORD_TOKEN|RTFC_TOKEN_BELT|RTFC_TAP_TOKEN_BELT): Ag' apps/rtfc/rtfc-secrets.sealed.yaml   # 3
```

**2. The config.** Copy it out of the rtfc checkout first: that repo is public,
and it only ignores a file named exactly `config.toml`.

```sh
mkdir -p ~/.config/rtfc && cp ../rtfc/config.toml ~/.config/rtfc/prod.toml
```

Edit `~/.config/rtfc/prod.toml`:

- in `[callers.belt]`, set `tap_url = "http://belt.belt.svc:8000/approvals/taps"`
- delete every other `[callers.…]` table. rtfc refuses to start if a caller's
  tokens are missing, and only belt's are sealed above

Check it with rtfc's own loader, then seal it:

```sh
(cd ../rtfc && uv run --env-file .env python -c '
import os
from rtfc import config
c = config.load(os.path.expanduser("~/.config/rtfc/prod.toml"))
for name, caller in c.callers.items():
    print(name, caller.tap_url, "approvers:", len(c.approvers_in(c.channel_for(caller))))')
# one line: belt http://belt.belt.svc:8000/approvals/taps approvers: 1

kubectl create secret generic rtfc-config -n rtfc \
  --from-file=config.toml="$HOME/.config/rtfc/prod.toml" --dry-run=client -o yaml \
  | kubeseal --format yaml > apps/rtfc/rtfc-config.sealed.yaml
```

**3.** Uncomment both files in `kustomization.yaml`, commit and push.

## Turning it on

rtfc and belt have to be able to reach each other, both ways: belt sends cards to
rtfc, and rtfc sends taps to belt.

| rtfc runs on | belt runs on | Asking | Tapping |
|---|---|---|---|
| Ariel | Ariel | works (today) | works |
| cluster | Ariel | only while a `kubectl port-forward` is open | fails safely: the card says the tap wasn't delivered, and nothing is approved |
| cluster | cluster | works | works |

So I'd try rtfc out on the cluster early, then move the two together.

### Trying it for ten minutes, belt still on Ariel

Needs the image built and both Secrets sealed and merged. It changes nothing in
git: suspending tells Flux to leave rtfc alone, and resuming makes Flux put it
back to 0. (The `flux` command is on Babbage if Ariel doesn't have it.)

1. Stop rtfc on Ariel (Ctrl-C). Only one copy may be connected.
2. Start the cluster's copy:
   ```sh
   flux suspend kustomization rtfc
   kubectl -n rtfc scale deploy/rtfc --replicas=1
   kubectl -n rtfc rollout status deploy/rtfc --timeout=2m   # ready means connected to Discord
   ```
   If it doesn't get ready: `kubectl -n rtfc logs deploy/rtfc`.
3. In a second terminal, `kubectl -n rtfc port-forward svc/rtfc 8100:8000`.
4. From the rtfc repo, post one test card (it pings you):
   ```sh
   uv run --env-file .env python - <<'PY'
   import os
   import httpx2
   card = {
       "request_id": "cluster-trial", "content_hash": "c1" * 32, "title": "rtfc on the cluster: test card",
       "sections": [{"provenance": "computed", "title": "What this is", "text": "A trial. Nothing is waiting on it."}],
       "why": [{"provenance": "fresh", "text": "Tap the button. The card should say the tap was not delivered."}],
       "buttons": [{"action": "test", "label": "Tap me", "style": "success"}],
   }
   answer = httpx2.post("http://localhost:8100/v1/asks", json=card, timeout=30,
                        headers={"Authorization": "Bearer " + os.environ["RTFC_TOKEN_BELT"]})
   print(answer.status_code, answer.text)
   PY
   ```
5. Tap it. **"tap not delivered" is the right answer here**: belt isn't on the
   cluster, so there is nobody to tell. `RtfcTapsNotDelivered` should reach
   Discord a few minutes later, which tests the alerts as well.
6. In Grafana, look at one `rtfc.tap` trace in Tempo. That's the last item in
   `components/otel/README.md`, "Done means".
7. Put it back, and start rtfc on Ariel again:
   ```sh
   flux resume kustomization rtfc
   kubectl -n rtfc get deploy rtfc    # 0/0
   ```

### For real, when belt moves

1. belt is on the cluster as Service `belt` in namespace `belt`, port 8000. If any
   of those differ, change `tap_url` and reseal the config. Its
   `BELT_BOT_URL` is `http://rtfc.rtfc.svc:8000`, and its two tokens are the same
   pair sealed here.
2. Stop belt and rtfc on Ariel.
3. Set `replicas: 1` in `deployment.yaml` and merge.
4. Ask for something small and approve it.

Cards posted from Ariel keep working if belt's database moved with it, because
the button only names a request and belt looks it up.

To go back: set `replicas: 0`, merge, wait for the pod to go, start Ariel's copy.

### If you want the cluster's rtfc before belt moves

It should be possible to send taps to belt on Ariel over Tailscale. I haven't
tried it.

- `tap_url = "http://<Ariel's Tailscale IP>:8010/approvals/taps"`, then reseal.
  Use the number, because the nodes don't use Tailscale's DNS names.
- Start belt with `--host <the same IP>`. By default it only listens to Ariel
  itself. macOS may ask whether to allow incoming connections.
- Keep the port-forward from the trial open, so belt can still ask.

Taps then fail whenever Ariel is asleep, and it's two more things to keep running
until belt moves, so I wouldn't unless belt's move stalls.

## Adding another caller

Add its `[callers.<name>]` table to the config, reseal it, and merge its two
tokens into the existing Secret (the others stay sealed):

```sh
# Makes one new token and seals it without showing it. The caller needs the same
# value, so seal it for the caller's namespace from the same variable.
T=$(openssl rand -base64 32)
printf '%s' "$T" | kubectl create secret generic rtfc-secrets -n rtfc \
  --from-file=RTFC_TOKEN_GATE=/dev/stdin --dry-run=client -o yaml \
  | kubeseal --format yaml --merge-into apps/rtfc/rtfc-secrets.sealed.yaml
```

Push the tokens and the config together. rtfc won't start on a config that names
a token it doesn't have.
