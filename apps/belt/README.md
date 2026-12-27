# belt's database

This folder is belt's production namespace. For now it holds only the database: a Postgres 19 that belt will use once it moves here from Ariel. The app's own manifests join this folder when that happens.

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

## First install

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

Do this when belt itself is about to run here. Until then belt on Ariel keeps using its own database, and anything it writes after the copy is not in the copy.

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

- **The dev database (`belt-dev`).** The plan has one, kept between sessions. Today belt's `skaffold.yaml` deploys the `belt-dev` namespace itself, so Ctrl-C on `skaffold dev` deletes the namespace, and it would take the database with it. belt has to stop owning that namespace first.
- **Barman**, until Garage exists. Adding it later is a new block in `database.yaml` and doesn't touch the data.
- **A second instance**, until Turing is a node. Then set `instances: 2` and `enablePDB: true`.
