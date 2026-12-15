# longhorn-ui

Puts the Longhorn UI at `https://longhorn.dawnfire.casa`, behind Traefik
basic auth. The UI has no login of its own, and anyone who reaches it can
delete volumes, so it never gets an Ingress without the Middleware.

| File | What |
|---|---|
| `middleware.yaml` | Traefik `basicAuth` Middleware reading Secret `longhorn-ui-basic-auth` |
| `ingress.yaml` | Ingress to the chart's `longhorn-frontend` Service, cert from `letsencrypt-prod` |
| `longhorn-ui-basic-auth.sealed.yaml` | The htpasswd line, sealed. Made by hand, below |

Flux applies this through `clusters/babbage/longhorn-ui.yaml`. Longhorn and
its namespace stay in `terraform/01-longhorn`.

## Making the sealed Secret

On a machine with `kubectl` pointed at the cluster and `kubeseal` installed,
from the repo root:

```sh
# Prompts for the password twice; it never lands in shell history.
# grep drops the blank line htpasswd prints after the entry.
htpasswd -nB cyrus | grep . > /tmp/longhorn-users

kubectl create secret generic longhorn-ui-basic-auth \
  --namespace longhorn-system \
  --from-file=users=/tmp/longhorn-users \
  --dry-run=client -o yaml \
  | kubeseal --format yaml \
  > infrastructure/longhorn-ui/longhorn-ui-basic-auth.sealed.yaml

rm /tmp/longhorn-users
```

`htpasswd` ships with macOS. `--format yaml` matters: without it kubeseal
prints JSON. The sealed file is safe to commit; the plain one never is.

To change the password or add a user, rerun the same steps (one `htpasswd`
line per user in the file) and commit the new sealed file.

## Checking it

```sh
flux get kustomizations longhorn-ui
kubectl -n longhorn-system get sealedsecret,secret longhorn-ui-basic-auth
kubectl -n longhorn-system get ingress longhorn-ui
kubectl -n longhorn-system get certificate longhorn-ui-tls
curl -sI https://longhorn.dawnfire.casa | head -1   # expect 401
```
