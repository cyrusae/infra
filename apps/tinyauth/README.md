# tinyauth

A small cookie-based login at `https://auth.dawnfire.casa`, used by Traefik's
forwardAuth to guard UIs that have no login of their own. First user: the
Longhorn UI.

Why not basic auth: Safari (and every browser on iPad) doesn't send saved
basic-auth credentials on websocket connections. The Longhorn UI keeps
reopening websockets, so Safari asked for the password over and over. A
session cookie is sent on websockets in every browser.

| File | What |
|---|---|
| `deployment.yaml` | tinyauth itself; sessions in SQLite on an emptyDir (a restart signs you out) |
| `ingress.yaml` | The login page at auth.dawnfire.casa |
| `middleware.yaml` | `forward-auth` Middleware other Ingresses point at |
| `tinyauth-users.sealed.yaml` | The users file, sealed. Made by hand, below |

To guard another app, add this annotation to its Ingress:

```yaml
traefik.ingress.kubernetes.io/router.middlewares: tinyauth-forward-auth@kubernetescrd
```

The session cookie is set for `dawnfire.casa`, so one sign-in covers every app
behind the Middleware. A session lasts a day. Three wrong passwords lock the
login for five minutes.

## Making the sealed Secret

Tinyauth reads the same `user:bcrypt-hash` lines as htpasswd. SealedSecrets
are tied to their namespace, so the Longhorn one can't be reused as it is, but
its contents can. From the repo root, with `kubectl` pointed at the cluster:

```sh
# Either reuse the Longhorn basic-auth user and password (no retyping):
kubectl -n longhorn-system get secret longhorn-ui-basic-auth \
  -o jsonpath='{.data.users}' | base64 -d > /tmp/tinyauth-users

# ...or make a new one (prompts twice; grep drops htpasswd's blank line):
# htpasswd -nB cyrus | grep . > /tmp/tinyauth-users

kubectl create secret generic tinyauth-users \
  --namespace tinyauth \
  --from-file=users=/tmp/tinyauth-users \
  --dry-run=client -o yaml \
  | kubeseal --format yaml \
  > apps/tinyauth/tinyauth-users.sealed.yaml

rm /tmp/tinyauth-users
```

To change the password or add a user, rerun with a new file (one line per
user) and commit the new sealed file. Tinyauth reads the file at start, so
restart it after: `kubectl -n tinyauth rollout restart deploy/tinyauth`.

## Checking it

```sh
flux get kustomizations tinyauth
kubectl -n tinyauth get pods,sealedsecret,secret
kubectl -n tinyauth get certificate tinyauth-tls
curl -sI https://auth.dawnfire.casa/api/healthz | head -1   # expect 200
curl -sI -H 'Accept: application/json' https://longhorn.dawnfire.casa | head -1   # expect 401
```
