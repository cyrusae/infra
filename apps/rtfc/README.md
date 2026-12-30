# rtfc

The Discord approval bot: callers (belt today, the homelab gate later) send it
approval cards over HTTP, it posts them to Discord and forwards button taps
back. belt's Skaffold copy in `belt-dev` is a caller of its own, `belt-dev`,
with the tokens from that namespace's `belt-secrets`; if that secret is
remade with new values, reseal them here ("Changing a token"). Source: the `rtfc` repo; its `docs/CONTRACT.md` is the guide for callers.

Callers reach it at `http://rtfc.rtfc.svc:8000`. There is no Ingress, on
purpose: the bot connects outward to Discord and needs no public endpoint.

## Only one copy, anywhere

Discord sends every button tap to every connected copy of the bot, and there is
one Discord application for development and production. A second copy (a
laptop run, or `skaffold run` into `rtfc-dev`) would also forward each tap, and
the card would show whichever answered last.

**Before merging the change that adds this directory, and before any later dev
run:** stop the other copy.

```sh
# from the rtfc repo: remove the dev copy
skaffold delete
# or, to use the dev copy for a while, park this one (Flux puts it back within
# 10 minutes unless the Kustomization is suspended)
flux suspend kustomization rtfc && kubectl -n rtfc scale deploy/rtfc --replicas=0
```

## Pieces

| Piece | Why |
|---|---|
| Deployment, 1 replica, `Recreate` | two gateway connections would each handle every tap |
| `rtfc-config` SealedSecret, mounted at `/etc/rtfc/config.toml` | callers, channels, approvers. No secrets in it, but it holds the Discord server's IDs and this repo is public |
| `rtfc-tokens` SealedSecret | `DISCORD_TOKEN`, and per caller `RTFC_TOKEN_<NAME>` (caller to bot) and `RTFC_TAP_TOKEN_<NAME>` (bot to caller) |
| `otel-env` ConfigMap, from `components/otel` | the OTLP endpoint and the other shared telemetry settings |
| Reloader annotation | config and tokens are read at startup, so the pod restarts when either changes |
| NetworkPolicy | in: callers' namespaces only. Out: DNS, the internet on 443 (Discord), Alloy, callers' tap endpoints |
| `PrometheusRule` | gateway disconnected, nothing reported, a tap not delivered, an unknown credential |
| Service, ClusterIP | what callers call |

No volume: the bot keeps no state beyond its config. A card's buttons carry
everything needed to handle a tap, so restarts lose nothing.

The pod is ready only once it is connected to Discord. With a token Discord
refuses, it logs the error and exits, so it shows as a crash loop.

## Releasing a new version

Merge to `main` in the rtfc repo. Tekton builds it and Flux deploys it a few
minutes later (`infrastructure/app-builds`, `infrastructure/image-updates`,
which also say how to roll back). A push that only touches docs releases nothing.

The bot is away for the few seconds the pods swap. Cards already in Discord keep
working afterwards; a button tapped in those seconds fails and has to be tapped
again. An ask belt tries to post just then is refused, and its plan stays a
draft. To hold releases for a while:

```sh
flux suspend image update rtfc
flux resume image update rtfc    # moves to the newest image right away
```

## Changing the config

The config is one sealed file. Unseal a copy, edit it, seal it again (from the
infra repo root; the file holds IDs, not tokens):

```sh
kubectl -n rtfc get secret rtfc-config -o jsonpath='{.data.config\.toml}' | base64 -d > /tmp/rtfc-config.toml
$EDITOR /tmp/rtfc-config.toml
kubectl create secret generic rtfc-config -n rtfc --from-file=config.toml=/tmp/rtfc-config.toml --dry-run=client -o yaml \
  | kubeseal --format yaml > apps/rtfc/rtfc-config.sealed.yaml
rm /tmp/rtfc-config.toml
```

The format is `config.example.toml` in the rtfc repo. A caller's `tap_url` is
its in-cluster address, e.g. `http://belt.belt.svc:8000/approvals/taps`.

## Adding a caller

1. Add `[callers.<name>]` and a `[[channels]]` entry with approvers to the
   config (above).
2. Add its two tokens to `rtfc-tokens` (below), under the variable names the
   config's `token_env` and `tap_token_env` give. The caller needs the same two
   values in its own secret.
3. Add its namespace to `networkpolicy.yaml`, in both directions.

## Changing a token

Merge one key into the sealed file; the others stay untouched:

```sh
# read -s keeps it out of shell history. No quotes around the value: Discord
# refuses a bot token that arrives with them.
read -rs V && printf '%s' "$V" | kubectl create secret generic rtfc-tokens -n rtfc \
  --from-file=DISCORD_TOKEN=/dev/stdin --dry-run=client -o yaml \
  | kubeseal --format yaml --merge-into apps/rtfc/rtfc-tokens.sealed.yaml; unset V
```

A caller's token has to change on the caller's side at the same time; until it
does, its requests are refused and `RtfcUnknownCredential` fires.

## Checking it

```sh
kubectl -n rtfc logs deploy/rtfc | grep 'connected to Discord'
kubectl -n rtfc port-forward svc/rtfc 8000 &   # port-forward is not subject to the NetworkPolicy
curl localhost:8000/readyz
```

In Grafana, what the bot showed and what was tapped:
`{namespace="rtfc"} | json | event="card_posted"` (also `tap`,
`status_updated`, `thread_posted`).
