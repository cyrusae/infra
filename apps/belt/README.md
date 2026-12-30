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
| `captures.yaml` | a 200Gi volume mounted in belt at `/captures` | where log probabilities go for lots that keep them in files; not backed up yet |
| `monitoring.yaml` | metrics and two alerts | tells you on Discord when the database is down or a dump is missed |
| `dumps-shell.yaml` | nothing; you apply it by hand | a throwaway pod for restoring a dump |
| `deployment.yaml`, `service.yaml` | belt itself, one pod | brings the schema up to date before it starts |
| `ingress.yaml` | `belt.dawnfire.casa/panel` | the break-glass page, and nothing else of belt's. From outside its login is Cloudflare Access, checked by belt; from the home network it has none |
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

Merge to `main` in the belt repo. Tekton builds it and Flux deploys it a few minutes later (`infrastructure/app-builds`, `infrastructure/image-updates`, which also say how to roll back). A push that only touches docs releases nothing.

A release restarts belt, so it waits while a run is sending and goes out once belt has been quiet for five minutes. To release anyway, or to stop releases until you say so:

```sh
flux resume image policy belt     # release now, even during a run
flux suspend image update belt    # no releases until you resume
flux resume image update belt     # moves to the newest image right away
```

The new pod applies any new migrations before the service starts; if one fails, belt stays down until you roll back or release a fix, because the old pod has already stopped.

### Secrets

`belt-secrets` holds four values to begin with, and a fifth once the break-glass page is set up:

| Key | What it is |
|---|---|
| `BELT_BOT_TOKEN` | what belt sends to the approval bot. Must equal rtfc's `RTFC_TOKEN_BELT` |
| `BELT_TAP_TOKEN` | what the bot sends to belt with a tap. Must equal rtfc's `RTFC_TAP_TOKEN_BELT` |
| `OPENROUTER_API_KEY` | production's own key for OpenRouter, used by nothing else. Keep a credit limit on it at OpenRouter: that limit is the floor under belt's own checks |
| `ANTHROPIC_API_KEY` | not used yet |
| `BELT_PANEL_ACCESS_AUD` | the audience tag of the break-glass page's Access application. Added later; see "Setting the page up" |

**Production has its own OpenRouter key.** Not the dev copy's and not one used anywhere else: belt's bill check compares a key's usage with the runs belt sent on that key, so a shared key can never agree. Make it at OpenRouter with a credit limit sized to what you expect to spend before you would want to be asked; raise the limit there when a study needs more.

To make the whole secret, with two new random tokens, the production OpenRouter key typed in (it is not shown), and the Anthropic key from belt's `.env`. Nothing is printed. From the infra repo root:

```sh
read -rs -p "production OpenRouter key: " ORK; echo
{ printf 'BELT_BOT_TOKEN=%s\nBELT_TAP_TOKEN=%s\nOPENROUTER_API_KEY=%s\n' \
    "$(openssl rand -hex 32)" "$(openssl rand -hex 32)" "$ORK"
  grep -E '^ANTHROPIC_API_KEY=' ../belt/.env | awk -F= '!seen[$1]++'; } \
  | kubectl create secret generic belt-secrets -n belt --from-env-file=/dev/stdin --dry-run=client -o yaml \
  | kubeseal --format yaml > apps/belt/belt-secrets.sealed.yaml; unset ORK
```

If the Anthropic key in `.env` is written with quotes around it, take them off first: they would be sealed as part of the value. To change the OpenRouter key later, merge just that key into the file (`--merge-into`, as in `apps/xteiro/README.md`).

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

`https://belt.dawnfire.casa/panel`. It shows each live plan, what is sending, what was spent and set aside, recent events and registered protocols, and has three kinds of button: pause everything, cancel a plan, halt a lot. Each takes a second tap and a reason. It can start nothing: resume, approve and grant stay in Discord. It shows no prompts or answers, and works when the approval bot is down.

**Two ways in, and belt decides which applies.**

- **From outside (cell data, anywhere): Cloudflare Access.** Access signs you in and puts a signed token on every request it lets through. belt verifies that token itself: signed by Cloudflare, for this application (its audience tag), for the `dawnfire` team, not expired.
- **From the home network or the tailnet: nothing.** There, Pi-hole sends the name straight to Traefik and the request never touches Cloudflare. belt lets it in with no sign-in. Being on the network is the login.

Why the second is sound, and what it costs:

- A request that did not come through Cloudflare can only be from the home network or the tailnet: Traefik's address is private, and the tunnel refuses anything Access has not signed.
- belt tells the two apart by the headers Cloudflare's edge adds to everything it carries, which someone on the internet cannot remove. So if the tunnel rule were ever set up without Access, those requests would still be refused by belt.
- A token that is present must be valid. There is no falling back from a bad sign-in to "it's the home network".
- **The cost: anything on the home Wi-Fi or the tailnet can press the stop buttons.** A guest's phone or a compromised gadget included. The buttons only stop things, which is why this was judged acceptable (Cyrus, 2026-12-27). Set `BELT_PANEL_TRUST_DIRECT` to `"off"` on the Deployment to require Access everywhere; at home the page then needs Pi-hole to forward this one name upstream.

> **Before exposing Traefik to the internet any other way, turn this off.** "No Cloudflare headers" is taken as proof that a request came from the home network. That is true only while the Cloudflare tunnel is the one way in from outside. A port forward on the router, a second tunnel or proxy without Access, Tailscale Funnel, or anything else that lets the internet reach Traefik directly would arrive with no Cloudflare headers and be let in with no login. Set `BELT_PANEL_TRUST_DIRECT` to `"off"` first.

There is no tinyauth on this Ingress.

Also:

- **Before the Cloudflare side is set up, the page already works from home** and refuses everything from outside.
- **If Cloudflare is down,** the page still works from home or over Tailscale, and the terminal commands below need neither.

### Setting the page up (Cloudflare side, by hand)

Needed for reaching the page from outside; from home it works without this. Not done by merging this folder. It uses the existing tunnel on Babbage (`/etc/cloudflared/config.yml`, the one `apps/claude-mcp` uses); its README has the gotchas from the first time. One hostname, in this order:

1. **An Access application first** (self-hosted) for `belt.dawnfire.casa`, with a policy that lets in only you by identity. Not a service token: this one is for a browser. Copy its **audience (AUD) tag**.
2. **Give belt the tag.** From the infra repo root, then commit and merge (Reloader restarts belt):

   ```sh
   read -r AUD && printf '%s' "$AUD" | kubectl create secret generic belt-secrets -n belt \
     --from-file=BELT_PANEL_ACCESS_AUD=/dev/stdin --dry-run=client -o yaml \
     | kubeseal --format yaml --merge-into apps/belt/belt-secrets.sealed.yaml; unset AUD
   ```

3. **The tunnel rule** in `/etc/cloudflared/config.yml`: the hostname, the service pointing at Traefik as the other rules do, `originServerName: belt.dawnfire.casa`, and an `access:` block with `required: true`, `teamName: dawnfire` and the same AUD tag.
4. **`cloudflared tunnel route dns <tunnel> belt.dawnfire.casa`**, which makes a record for that one name ahead of the wildcard.
5. **Restart cloudflared.** It reads the file only at start.

Then, from a phone on cellular with Tailscale off: open `https://belt.dawnfire.casa/panel`. Expect Cloudflare's sign-in, then the page. From a computer:

```sh
# through Cloudflare, not signed in: Access's redirect, not the page
curl --doh-url https://1.1.1.1/dns-query -sI https://belt.dawnfire.casa/panel | head -3
# straight to Traefik, as the home network does: the page (200)
curl -sk --resolve belt.dawnfire.casa:443:192.168.4.240 -o /dev/null -w '%{http_code}\n' https://belt.dawnfire.casa/panel
```

To let a second person in later, add them to the Access policy. `BELT_PANEL_ACCESS_EMAILS` on the Deployment can narrow it further to listed addresses.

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
- **The Cloudflare side of the break-glass page.** See "Setting the page up".
- **Barman**, until Garage exists. Adding it later is a new block in `database.yaml` and doesn't touch the data.
- **A second instance**, until Turing is a node. Then set `instances: 2` and `enablePDB: true`.
