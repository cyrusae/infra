# longhorn-ui

Puts the Longhorn UI at `https://longhorn.dawnfire.casa`, behind the cookie
login in `apps/tinyauth`. The UI has no login of its own, and anyone who
reaches it can delete volumes, so it never gets an Ingress without one.

| File | What |
|---|---|
| `ingress.yaml` | Ingress to the chart's `longhorn-frontend` Service, cert from `letsencrypt-prod`, through `tinyauth-forward-auth` |

Flux applies this through `clusters/babbage/longhorn-ui.yaml`, which waits for
the `tinyauth` Kustomization. Longhorn and its namespace stay in
`terraform/01-longhorn`.

Until Dec 27 this used Traefik basic auth. Safari doesn't send basic-auth
credentials on websockets, and the UI keeps reopening them, so Safari asked
for the password again and again. See `apps/tinyauth/README.md`.

## Checking it

```sh
flux get kustomizations longhorn-ui
kubectl -n longhorn-system get ingress longhorn-ui
curl -sI -H 'Accept: application/json' https://longhorn.dawnfire.casa | head -1   # expect 401
```

In a browser, the address should send you to auth.dawnfire.casa and back.
