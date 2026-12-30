# Dot's builds, and the card that releases them

A push to Dot's `main` that changes her code builds her four images, tests them, and asks you on Discord whether to release them. Nothing goes live without your tap.

In this file "I" is Claude, who wrote it, and "you" is Cyrus.

## Why she isn't in `../repos`

- **Her repo is private,** so reading it takes a key.
- **One commit makes four images,** from a Dockerfile in `poc/`.
- **She writes some of her own code.** You approve each change on Discord, and that merges it. If merging also deployed it, one tap would put new code live, including changes to what contains her. Merging and releasing stay two decisions.

## What happens

1. Flux checks her repo once a minute. Only code counts: she saves her memory to `main` every ten minutes, and that builds nothing.
2. The listener (`../pipeline/listener.yaml`) starts `release-dot`.
3. `build` makes the four images. `test` runs her test suite inside the new workbench image, with no network. If anything fails, Discord gets **ImageBuildFailed** and there's no card.
4. `ask` tells `release-gate`, which posts a card: the version, the test result, and the commits she isn't running yet.
5. **Release it** copies the version onto a list in the registry, `dot-release`. Flux deploys the newest version on that list (`infrastructure/image-updates/dot.yaml`) by writing its tag into `apps/dot/kustomization.yaml`.
6. **Not now** changes nothing. The button stays, so you can release it later.

## Who can release her

`release-gate` can, and only after your tap. It's a small script (`release_gate.py`) with the registry login and its own rtfc tokens. It has no key to this repo or to the cluster. Dot has no access to it, and her test run can't reach it to post a card of its own.

The card's hash is made from the four images, so if one of them is replaced after the card is posted, the tap is refused.

**The registry login is the weak point:** anyone who has it could put a version on the list themselves. It's in this namespace and on your Mac, never in Dot's.

## Setup (once)

Needs #93 (Dot) and #92 (Flux writes tags) merged first. From the infra repo root, on this branch:

```sh
umask 077
# 1. A key that can read Dot's repo and nothing else, for Flux and for the build.
K=$(mktemp -d) && ssh-keygen -q -t ed25519 -N '' -C dot-builds -f $K/identity
gh repo deploy-key add $K/identity.pub --repo cyrusae/dot --title dot-builds
gh api meta --jq '.ssh_keys[] | select(startswith("ssh-ed25519")) | "github.com " + .' > $K/known_hosts
for ns in flux-system app-builds; do
  [ $ns = flux-system ] && f=dot-source-flux || f=dot-source
  kubectl create secret generic dot-source -n $ns --from-file=$K/identity --from-file=$K/identity.pub \
    --from-file=$K/known_hosts --dry-run=client -o yaml \
    | kubeseal --format yaml > infrastructure/app-builds/dot/$f.sealed.yaml
done
rm -r $K

# 2. Two tokens, sealed for release-gate and for rtfc.
A=$(openssl rand -hex 32); B=$(openssl rand -hex 32)
kubectl create secret generic release-gate-tokens -n app-builds \
  --from-literal=RTFC_TOKEN=$A --from-literal=RTFC_TAP_TOKEN=$B --dry-run=client -o yaml \
  | kubeseal --format yaml > infrastructure/app-builds/dot/release-gate-tokens.sealed.yaml
kubectl create secret generic rtfc-tokens -n rtfc \
  --from-literal=RTFC_TOKEN_DOT_RELEASES=$A --from-literal=RTFC_TAP_TOKEN_DOT_RELEASES=$B --dry-run=client -o yaml \
  | kubeseal --format yaml --merge-into apps/rtfc/rtfc-tokens.sealed.yaml
unset A B
```

3. Add the caller to rtfc's config ("Changing the config" in `apps/rtfc/README.md`), with the same channel and approvers as Dot's own cards:

   ```toml
   [callers.dot-releases]
   channel = <the channel for Dot's cards>
   tap_url = "http://release-gate.app-builds.svc:8000/approvals/taps"
   token_env = "RTFC_TOKEN_DOT_RELEASES"
   tap_token_env = "RTFC_TAP_TOKEN_DOT_RELEASES"
   ```

4. Commit the sealed files and merge. The first build starts within a couple of minutes, and ends with a card.
5. Tap **Release it**, then add `- dot.yaml` to `infrastructure/image-updates/kustomization.yaml` and merge. In that order: until something has been released the list doesn't exist, and Flux would raise `AutomaticDeploysStuck` over it.

None of this starts Dot. While her Deployments are at `replicas: 0`, a release only changes which version she'll start with.

## Going back to an earlier version

Pause first, or Flux puts the newer one back:

```sh
flux suspend image update dot
git pull && git log --oneline apps/dot     # find the "dot: old -> new" commit
git revert <that commit> && git push
```

`flux resume image update dot` once a fixed version has been released. An older card can't do this: a card for anything older than the newest release says "out of date".

## When something is wrong

- **No card after a push:** did it change code? Then look at the run: `kubectl -n app-builds get pipelineruns -l dawnfire.casa/app=dot`.
- **A run failed for a reason outside the code, or you want the card again:** `manual-run.yaml`. The command is at the top of that file.
- **"couldn't release" on the card:** nothing changed. The reason is on the card, and the button is still there.
- **Released, but she's still on the old version:** `flux get images all`.
