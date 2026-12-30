# buildkit

A rootless BuildKit daemon on Babbage, for building container images natively
on amd64 from anywhere your kubeconfig works (Ariel included). Images go to the
in-cluster registry at `registry.dawnfire.casa`. Apps that build on every push
use this same pod, through Tekton (`infrastructure/app-builds`).

## Pieces

| Piece | Where | Why |
|---|---|---|
| `buildkitd-0` StatefulSet + 30Gi cache PVC | this directory (Flux) | the builder |
| `buildkitd` AppArmor profile | `ansible/roles/buildkit_host` (Babbage) | Ubuntu 24.04+ blocks the user namespaces rootless BuildKit needs |
| `coredns-custom` | `infrastructure/coredns-custom` (Flux) | the pod resolves `*.dawnfire.casa` through Pi-hole, so it can push to the registry |
| registry basic auth | `terraform/11-registry` | the registry had no login |
| hosts entry + `registries.yaml` | `ansible/roles/k3s_registry` (every k3s node) | k3s pulls with the node's resolver (1.1.1.1) and needs the login |

## Apply order

1. `site.yml --limit babbage --tags buildkit_host` (loads the AppArmor
   profile). The pod won't start without it: it waits with an AppArmor error.
2. Merge; Flux applies `coredns-custom` and `buildkit`.
3. Pick a registry username and password. Put the password in
   `ansible/group_vars/all/vault.yml` as `vault_registry_password`, and the
   htpasswd line in the `registry-htpasswd` SealedSecret (see
   `terraform/11-registry` and `infrastructure/adopted-secrets`).
4. `site-k3s.yml --tags k3s_registry` (hosts entry, `registries.yaml`, k3s
   restart on each node).
5. `terraform apply` in `11-registry` (turns auth on).

## On Ariel (once)

You need the Docker CLI and the buildx plugin, but no Docker daemon:

```bash
brew install docker docker-buildx
# Tell the docker CLI where Homebrew put buildx (see `brew info docker-buildx`).

docker buildx create --name babbage --driver remote \
  'kube-pod://buildkitd-0?namespace=buildkit'
docker buildx inspect babbage --bootstrap   # should list linux/amd64

docker login registry.dawnfire.casa         # buildx forwards this login to the pod
```

`kube-pod://` runs `kubectl exec` under the hood, so `kubectl` has to work
(Tailscale up, right context selected). Add `&context=<name>` to the URL to
pin a kubeconfig context.

## Building

```bash
docker buildx build --builder babbage --platform linux/amd64 \
  -t registry.dawnfire.casa/<app>:<tag> --push .
```

Then in a manifest: `image: registry.dawnfire.casa/<app>:<tag>`.

## Checking on it

```bash
kubectl -n buildkit logs buildkitd-0
docker buildx du --builder babbage          # cache use
docker buildx prune --builder babbage       # clear the cache by hand
```

## If rootless won't start

If the pod logs say `fork/exec /proc/self/exe: permission denied` or mention
`apparmor_restrict_unprivileged_userns`, the profile isn't loaded or isn't
applied. Check `sudo aa-status | grep buildkitd` on Babbage. The fallback is
the rootful image (`v0.35.2`, no `-rootless`) with `privileged: true`, which
needs no profile but runs build steps as real root.
