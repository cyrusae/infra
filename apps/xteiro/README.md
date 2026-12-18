# xteiro

Zotero ⇄ Xteink X4 server (OPDS library, highlight sync, reading progress) at
`xteiro.dawnfire.casa`. Source: the `xteiro` repo; its `docs/DEPLOY.md` covers
what the settings mean.

## Pieces

| Piece | Why |
|---|---|
| Deployment, 1 replica, `Recreate` | owns a SQLite sync database and writes to Zotero; two copies would double-write |
| `xteiro-data` PVC (`longhorn-bulk`, 5Gi) at `/data` | EPUB library, downloaded PDFs, sync database, **every build's provenance** |
| `xteiro-config` ConfigMap | non-secret settings (tag, finish behaviour, highlight colour, public URL) |
| `otel-env` ConfigMap, from `components/otel` | the OTLP endpoint and the other shared telemetry settings |
| `xteiro-zotero` SealedSecret | `ZOTERO_API_KEY`, `ZOTERO_USER_ID` |
| `xteiro-device-login` SealedSecret | `XTEIRO_SYNC_USER`, `XTEIRO_SYNC_PASSWORD` (what you type on the X4 for OPDS, CrossPoint Sync and BookOrbit) |
| `xteiro-mistral` SealedSecret, optional | `MISTRAL_KEY` (OCR; the server starts without it) |
| Reloader annotation | the pod reads settings and secrets at startup, so it restarts when any of them change |
| `PrometheusRule` | pulls stopped, no successful pull at all, Zotero writes stuck retrying |
| Ingress (Traefik, Let's Encrypt) | TLS ends at Traefik; the X4 must use `https://` because Traefik redirects plain HTTP and the reader doesn't follow redirects on sync uploads |

PDFs come from the Zotero Web API (Zotero file sync is on), so no storage mount.

## Releasing a new version

From the xteiro repo, on Ariel:

```sh
TAG=$(git rev-parse --short HEAD)
docker buildx build --builder babbage --platform linux/amd64 \
  -t registry.dawnfire.casa/xteiro:$TAG --push .
```

Then set `newTag` in `kustomization.yaml` to `$TAG` and merge. If the release
bumps xteiro's `BUILDER_VERSION`, the next pull rebuilds every book; see the
xteiro README "Upgrading" for the device side.

## Changing a secret

The sealed files are the source of truth on the cluster; the laptop `.env` isn't
read here. To change one value, merge just that key into its file (the other
keys stay sealed and untouched). From the infra repo root:

```sh
# e.g. a new device password. read -s keeps it out of shell history.
read -rs PW && printf '%s' "$PW" | kubectl create secret generic xteiro-device-login -n xteiro \
  --from-file=XTEIRO_SYNC_PASSWORD=/dev/stdin --dry-run=client -o yaml \
  | kubeseal --format yaml --merge-into apps/xteiro/xteiro-device-login.sealed.yaml; unset PW
```

Commit and merge; Reloader restarts the pod. A new device password also has to
be entered on the X4 (OPDS, CrossPoint Sync and BookOrbit).

To reseal a whole secret from the xteiro `.env` (values never printed):

```sh
grep -E '^(ZOTERO_API_KEY|ZOTERO_USER_ID)=' ../xteiro/.env | awk -F= '!seen[$1]++' \
  | kubectl create secret generic xteiro-zotero -n xteiro --from-env-file=/dev/stdin --dry-run=client -o yaml \
  | kubeseal --format yaml > apps/xteiro/xteiro-zotero.sealed.yaml
```

(`xteiro-device-login`: `XTEIRO_SYNC_USER|XTEIRO_SYNC_PASSWORD`; `xteiro-mistral`: `MISTRAL_KEY`.)

## Moving over from the laptop (once)

The laptop's data directory (the xteiro checkout: `cache/` and `out/`) holds the
provenance for every EPUB already on the device. Carry it over so those copies
keep mapping highlights, and so nothing rebuilds.

1. On the X4, **Sync Progress** on every book with new highlights, while the
   laptop server is still running.
2. Stop the laptop server (`xteiro serve`). From here on only one server may run.
3. Merge this directory. It lands with `replicas: 0`, so Flux creates the
   volume, config and secret but no server yet.
4. Copy the data in with a throwaway pod on the same volume:
   ```sh
   kubectl -n xteiro run copy --image=busybox --restart=Never --overrides='{"spec":{"securityContext":{"runAsUser":1000,"fsGroup":1000},"containers":[{"name":"copy","image":"busybox","command":["sleep","3600"],"volumeMounts":[{"name":"d","mountPath":"/data"}]}],"volumes":[{"name":"d","persistentVolumeClaim":{"claimName":"xteiro-data"}}]}}'
   kubectl -n xteiro wait --for=condition=Ready pod/copy
   cd ~/GitHere/xteiro && COPYFILE_DISABLE=1 tar --no-mac-metadata -cf - cache out \
     | kubectl -n xteiro exec -i copy -- tar xf - -C /data
   kubectl -n xteiro exec copy -- du -sh /data/cache /data/out   # ~246M and ~58M
   kubectl -n xteiro delete pod copy
   ```
   Then set `replicas: 1` in `deployment.yaml` and merge. (`XteiroNoSuccessfulPull`
   fires if the server stays at zero replicas for over an hour; that's expected
   mid-cutover.)
5. Check: `curl https://xteiro.dawnfire.casa/status` shows the library count;
   `kubectl -n xteiro logs deploy/xteiro` shows the first pull finding nothing to rebuild.
6. On the X4, change the server in **OPDS**, **CrossPoint Sync** and **BookOrbit**
   to `https://xteiro.dawnfire.casa` (OPDS: `…/opds`). Same credentials. The
   reader resolves the name through Pi-hole's `*.dawnfire.casa` wildcard, so it
   needs Pi-hole as its DNS server (the LAN default).

   If HTTPS turns out flaky on the reader (it's untested on the X4; the firmware
   checks free heap before TLS requests), the fallback is a second Service of
   type `LoadBalancer` on port 8722 from MetalLB, used as `http://<ip>:8722`,
   bypassing Traefik.

Keep the laptop's `cache/` as a backup until this volume has an off-node backup.

## When the cluster grows

- The volume can follow the pod to another node (Longhorn attaches it wherever
  the pod lands), and `Recreate` keeps the old pod from holding it. Once a second
  node has Longhorn storage, raise this volume's replicas to 2 in the Longhorn UI
  (Volume → Update Replicas Count); `longhorn-bulk` creates it with 1.
- `nodeSelector: kubernetes.io/arch: amd64` keeps it off ARM nodes, since the
  image is amd64-only.
- A backup job that mounts this ReadWriteOnce volume must run on the node where
  the pod is (pod affinity), or back up through Longhorn instead.

## Backups (to do)

Longhorn has no backup target, so this volume has no off-disk copy yet. Provenance can't be regenerated (a rebuild makes a new EPUB, and old
device copies would no longer map). Until Longhorn backups exist, periodically:

```sh
kubectl -n xteiro exec deploy/xteiro -- tar cf - -C /data cache out > xteiro-data-$(date +%F).tar
```
