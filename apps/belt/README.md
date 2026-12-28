# belt

This folder is belt's production namespace: the service, and the Postgres 19 database it uses. belt sends requests to model APIs under a person's approval and keeps what was asked and answered. Source: the `belt` repo; its README lists the routes.

The dev copy (`belt-dev`, beside `rtfc-dev`) is deployed from belt's own repo with Skaffold and isn't in this folder.

In this file "I" is Claude, who wrote it, and "you" is Cyrus.

## Words

- **CNPG** (CloudNativePG): the operator in `infrastructure/cnpg`. An **operator** is a program on the cluster that watches for one kind of object and keeps the real thing matching it. You describe a database in YAML; it creates the pod, disks, passwords and certificates, and restarts Postgres if it dies.
- **CRD** (custom resource definition): how an operator teaches Kubernetes a new kind of object. CNPG adds `Cluster`.
- **Cluster**: confusingly, CNPG's word for one Postgres installation, not the k3s cluster. `belt-db` is a Cluster with one instance.
- **PVC** (persistent volume claim): a request for disk space that outlives the pod using it.
- **WAL** (write-ahead log): Postgres writes every change here before it touches the tables, so it can recover after a crash.
- **Dump**: a `pg_dump` file, the whole database as one portable file. Any later Postgres can load it.

## Pieces

| File | What it makes | Why |
|---|---|---|
| `namespace.yaml` | the `belt` namespace | belt can only read Secrets in its own namespace, so the database lives next to the app |
| `database.yaml` | the `belt-db` Cluster | the database itself: 50Gi for data, 10Gi for WAL, 2Gi of memory |
| `backup.yaml` | a nightly dump at 3:15 AM and the 20Gi volume it lands on | a way back from a mistake; keeps 7 |
| `monitoring.yaml` | metrics and two alerts | tells you on Discord when the database is down or a dump is missed |
| `dumps-shell.yaml` | nothing; you apply it by hand | a throwaway pod for restoring a dump |
| `deployment.yaml`, `service.yaml` | belt itself, one pod | brings the schema up to date before it starts |
| `ingress.yaml` | `belt.dawnfire.casa/panel`, behind tinyauth | the break-glass page, and nothing else of belt's |
| `belt-secrets.sealed.yaml` | the Secret `belt-secrets` | the two tokens shared with the approval bot, and the API keys |
| `networkpolicy.yaml` | limits on belt's pods | in from the bot and from Traefik; out to DNS, the database, the bot, telemetry and HTTPS |
| `prometheusrule.yaml` | six alerts from belt's own metrics | down, can't reach its database, can't reach the bot, something undelivered, a lot waiting on you, a batch overdue |

From `database.yaml`, CNPG makes the rest:

- **`belt-db-1`**: the Postgres pod.
- **`belt-db-rw`**: the Service belt connects to. `-ro` and `-r` are for read-only copies, which don't exist yet.
- **`belt-db-app`**: the Secret with the login. Its `uri` key is a complete `BELT_DSN`, so belt's Deployment needs only:

  ```yaml
  env:
    - name: BELT_DSN
      valueFrom:
        secretKeyRef:
          name: belt-db-app
          key: uri
  ```

  You never set or seal a password for this database.

## The service

### Releasing

From a clean checkout of the belt commit to release:

```sh
TAG=$(git rev-parse --short HEAD)
docker buildx build --builder babbage --platform linux/amd64 \
  -t registry.dawnfire.casa/belt:$TAG --push .
```

Then set `newTag` in `kustomization.yaml` to `$TAG` and merge. The new pod applies any new migrations before the service starts; if one fails, the old pod keeps serving.

### Secrets

`belt-secrets` holds four values:

| Key | What it is |
|---|---|
| `BELT_BOT_TOKEN` | what belt sends to the approval bot. Must equal rtfc's `RTFC_TOKEN_BELT` |
| `BELT_TAP_TOKEN` | what the bot sends to belt with a tap. Must equal rtfc's `RTFC_TAP_TOKEN_BELT` |
| `OPENROUTER_API_KEY` | belt's key for OpenRouter. Keep a credit limit on it at OpenRouter: that limit is the floor under belt's own checks |
| `ANTHROPIC_API_KEY` | not used yet |

To make the whole secret, with two new random tokens and the keys from belt's `.env` (nothing is printed). From the infra repo root:

```sh
{ printf 'BELT_BOT_TOKEN=%s\nBELT_TAP_TOKEN=%s\n' "$(openssl rand -hex 32)" "$(openssl rand -hex 32)"
  grep -E '^(OPENROUTER_API_KEY|ANTHROPIC_API_KEY)=' ../belt/.env | awk -F= '!seen[$1]++'; } \
  | kubectl create secret generic belt-secrets -n belt --from-env-file=/dev/stdin --dry-run=client -o yaml \
  | kubeseal --format yaml > apps/belt/belt-secrets.sealed.yaml
```

If a key in `.env` is written with quotes around it, take them off first: they would be sealed as part of the value.

The two tokens then have to reach rtfc. Once this folder has been applied and the Secret exists on the cluster, copy them into rtfc's sealed file without printing them:

```sh
for pair in BELT_BOT_TOKEN:RTFC_TOKEN_BELT BELT_TAP_TOKEN:RTFC_TAP_TOKEN_BELT; do
  kubectl -n belt get secret belt-secrets -o jsonpath="{.data.${pair%%:*}}" | base64 -d \
    | kubectl create secret generic rtfc-tokens -n rtfc --from-file="${pair##*:}"=/dev/stdin --dry-run=client -o yaml \
    | kubeseal --format yaml --merge-into apps/rtfc/rtfc-tokens.sealed.yaml
done
```

Commit and merge; Reloader restarts rtfc. To change one value later, merge just that key (`--merge-into`), as in `apps/xteiro/README.md`.

### Reaching it

belt has no address outside the cluster. From a machine with `kubectl`:

```sh
kubectl -n belt port-forward svc/belt 8000:8000
```

Agents then use `http://localhost:8000` with their own belt token. To make a token, or run any other belt command against production's data:

```sh
kubectl -n belt exec deploy/belt -c belt -- python -m belt.clients add <name> --write --project <project>
```

### The break-glass page

`https://belt.dawnfire.casa/panel`, behind the tinyauth login. It shows each live plan, what is sending, what was spent and set aside, recent events and registered protocols, and has three kinds of button: pause everything, cancel a plan, halt a lot. Each takes a second tap and a reason. It can start nothing: resume, approve and grant stay in Discord. It shows no prompts or answers, and works when the approval bot is down.

**Out of the box it opens only from home or over Tailscale.** Every name under `dawnfire.casa` resolves to Traefik's address on the home network (192.168.4.240). To open it from plain cell data it has to go through the Cloudflare tunnel; see "Reaching the page from anywhere" below. That part is by hand and is not done by merging this folder.

tinyauth is the only lock on it. belt adds what it can (a stop needs a fresh token from the page, a reason and a second step; a request from another site is refused; the page answers only for its own host name), but removing the middleware annotation from `ingress.yaml` would let anyone who can reach the address stop belt.

### Reaching the page from anywhere (Cloudflare side, by hand)

Not done yet. This uses the existing tunnel on Babbage (`/etc/cloudflared/config.yml`, the one `apps/claude-mcp` uses); its README has the gotchas from the first time.

**Two hostnames have to go through the tunnel, not one.** The page is behind tinyauth, and tinyauth sends a browser with no session to `auth.dawnfire.casa` to sign in. From cell data that name also resolves to the home network today, so the sign-in page would never load. Route both:

- `belt.dawnfire.casa`: the page.
- `auth.dawnfire.casa`: tinyauth's sign-in.

In this order, for each hostname:

1. **An Access application first** (self-hosted), with a policy that lets in only you by identity (your email, with whatever sign-in method Access is set up for). Not a service token: this one is for a browser. A routed hostname with no Access app in front is open to anyone.
2. **The tunnel rule** in `/etc/cloudflared/config.yml`: the hostname, the service pointing at Traefik as the other rules do, `originServerName` set to that hostname, and an `access:` block with `required: true`, `teamName: dawnfire` and that application's own AUD tag.
3. **`cloudflared tunnel route dns <tunnel> <hostname>`**, which makes a record for that one name ahead of the wildcard.
4. **Restart cloudflared.** It reads the file only at start.

Then, from a phone on cellular with Tailscale off: open `https://belt.dawnfire.casa/panel`. Expect Cloudflare's sign-in, then tinyauth's, then the page. From a computer, `curl --doh-url https://1.1.1.1/dns-query -I https://belt.dawnfire.casa/panel` should answer with Access's redirect, not the page and not a timeout.

What this exposes: tinyauth's sign-in and the break-glass page, each behind Access. `auth.dawnfire.casa` also guards the Longhorn UI, but Longhorn's own hostname is not routed, so it stays home-only. At home, Pi-hole's wildcard still sends both names straight to Traefik, so nothing changes there.

### Stopping it from a terminal

Starting anything needs your tap through the approval bot. Stopping never needs the bot, or an agent:

```sh
kubectl -n belt exec deploy/belt -c belt -- python -m belt.stop status
kubectl -n belt exec deploy/belt -c belt -- python -m belt.stop cancel <plan> "why"
kubectl -n belt exec deploy/belt -c belt -- python -m belt.stop pause-all "why"
```

These take effect before they return. Requests already sent, and batches at a provider, are not recalled; `status` and `cancel` say how much may still come in. A paused plan resumes only by the Resume button on its card. If the bot is down, belt keeps the notice and posts it when the bot is back, saying when the stop really happened.

### Alerts

`prometheusrule.yaml` (belt) and `monitoring.yaml` (the database) hold eight alerts. `alerts.test.yaml` has cases for each: when it must fire, when it must not, and that the dev copy never sets one off. After changing a rule, run them (needs only Docker):

```sh
apps/belt/test-alerts.sh
```

### Telemetry

belt follows `components/otel`: traces and metrics as `job="belt"`, logs as JSON on stdout. A tap shows as one trace from rtfc into belt and back. Nothing in a prompt, an answer or a card goes on a span or a metric.

## First install of the database

1. **Label Babbage.** The database only runs on nodes labelled as storage nodes, and Babbage doesn't have the label yet. PR #52 sets the same label from Ansible later; doing it by hand first is harmless.

   ```sh
   kubectl label node babbage dawnfire.casa/storage=true
   ```

2. **Merge.** Flux installs the operator, waits for it, then creates the database.

3. **Check it.** Wait for `Cluster in healthy state`. A pod stuck in `Pending` means step 1 was missed; label the node and it carries on by itself.

   ```sh
   kubectl -n belt get cluster,pods
   ```

4. **Take the first dump** instead of waiting for tonight, so you know it works.

   ```sh
   kubectl -n belt create job --from=cronjob/belt-db-dump first-dump
   kubectl -n belt logs -f job/first-dump
   ```

## Moving belt's data from Ariel

Done on 2026-12-27: all 35 tables matched row for row, and belt on Ariel was stopped first. The steps are kept for the record, and for doing it again from a later dump.

1. Stop belt on Ariel.
2. From the belt checkout, bring its schema up to date and dump it:

   ```sh
   uv run python -m belt.db
   docker compose exec -T db pg_dump -Fc -U belt belt > ~/belt-laptop.dump
   ```

3. Load it into the empty database. `--role=belt` makes belt own the tables.

   ```sh
   kubectl -n belt exec -i belt-db-1 -c postgres -- \
     pg_restore --exit-on-error --no-owner --role=belt -d belt < ~/belt-laptop.dump
   ```

4. Count every table on both sides; the two lists should match. Keep the Docker volume on Ariel until they do. It's the only other copy.

   ```sh
   Q="select table_name, (xpath('/row/n/text()', query_to_xml(format('select count(*) as n from %I', table_name), false, true, '')))[1] as rows from information_schema.tables where table_schema = 'public' and table_type = 'BASE TABLE' order by 1"
   docker compose exec -T db psql -U belt belt -c "$Q"
   kubectl -n belt exec belt-db-1 -c postgres -- psql belt -c "$Q"
   ```

## What the backups do and don't cover

**Covered:** a bad migration, a dropped table, a deleted project. You go back to 3:15 that morning, or any of the last 7 nights.

**Not covered: Babbage's data disk dying.** The database and its dumps are on the same drive, because it's the only storage the cluster has. Two things fix that, and neither exists yet:

- Continuous backups to Garage on Turing (**Barman**, which ships the WAL as it's written, so you lose minutes and not a day). This needs Turing on Linux.
- The nightly offsite copy to Google Drive (**VolSync**, planned, not installed).

Until one of them is running, put a copy on Ariel after any run you'd hate to pay for twice:

```sh
mkdir -p ~/belt-backups
kubectl -n belt exec belt-db-1 -c postgres -- \
  pg_dump -Fc --exclude-extension=pg_stat_statements belt > ~/belt-backups/belt-$(date +%F).dump
```

## Restoring a dump

Start the throwaway pod, which has the dumps mounted at `/dumps` and belt's login in `BELT_DSN`:

```sh
kubectl apply -f apps/belt/dumps-shell.yaml
kubectl -n belt wait --for=condition=Ready pod/dumps-shell
kubectl -n belt exec dumps-shell -- ls -lh
```

**Practice, or get one thing back,** by loading the dump beside the real database:

```sh
kubectl -n belt exec belt-db-1 -c postgres -- createdb -O belt belt_drill
kubectl -n belt exec dumps-shell -- bash -c \
  'pg_restore --exit-on-error --no-owner -d "${BELT_DSN%/belt}/belt_drill" belt-<when>.dump'
# look around with: psql "${BELT_DSN%/belt}/belt_drill"   (inside the pod)
kubectl -n belt exec belt-db-1 -c postgres -- dropdb belt_drill
```

**Replace the real database.** This throws away everything since the dump. Stop belt first. It's one transaction, so it either finishes or changes nothing.

```sh
kubectl -n belt exec dumps-shell -- bash -c \
  'pg_restore --clean --if-exists --no-owner --exit-on-error --single-transaction -d "$BELT_DSN" belt-<when>.dump'
```

Then `kubectl -n belt delete pod dumps-shell`.

## Things that would hurt

- **Never delete the `belt-db` Cluster or the `belt` namespace** to "start fresh". CNPG deletes the volumes with the Cluster. Flux can't do it by accident: pruning is off for this folder, and the objects themselves are marked never to be pruned.
- **Volumes only grow.** Raise `size` in `database.yaml` and merge; there's no way back down.
- **Postgres 20 is not a routine bump.** It converts the files in place with the database offline. Renovate will label that PR `upgrade-order`.
- **Longhorn backups, if you ever turn them on:** Longhorn puts every volume that has no recurring job of its own into the `default` group. Give these volumes a group of their own first, or Longhorn will copy a running database's files, which is the weaker kind of backup.

## Not here yet

- **An address for agents outside the cluster.** Agents reach belt through a port-forward. Only the break-glass page has an Ingress.
- **A way to reach the break-glass page from plain cell data.** See "The break-glass page".
- **Barman**, until Garage exists. Adding it later is a new block in `database.yaml` and doesn't touch the data.
- **A second instance**, until Turing is a node. Then set `instances: 2` and `enablePDB: true`.
