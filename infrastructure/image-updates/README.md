# image-updates

Puts a new image into production without anyone editing a tag. Flux watches the registry, finds the newest image Tekton built (`infrastructure/app-builds`), writes its tag into `apps/<app>/kustomization.yaml` and pushes that commit to `main`. From there it deploys like anything you merge.

In this file "I" is Claude, who wrote it, and "you" is Cyrus.

**This means a push to an app's `main` goes live with nobody looking in between.** Database changes included. The place to look is the app's own pull request.

## Pieces

| File | What it is |
|---|---|
| `<app>.yaml` | three objects per app: `ImageRepository` lists the tags, `ImagePolicy` picks the newest, `ImageUpdateAutomation` commits it |
| `kustomization.yaml` | the on/off list |
| `monitoring.yaml` | the `AutomaticDeploysStuck` alert |
| `registry-login.sealed.yaml` | the registry login, sealed by you |

Only tags like `20261228-111327-91d902f` count. Skaffold's dev images and anything you build by hand are tagged with a bare commit, so they never go to production from here.

The commits are made by "Flux", with messages like `xteiro: a4cf93c -> 20261228-111327-a4cf93c`, so `git log apps/xteiro` is the list of releases. Pull before you push to this repo: `main` now moves by itself.

## Setup (once)

1. **Flux must be able to push here.** On GitHub, open infra's Settings, then Deploy keys. The key Flux uses should say "Read/write". A read-only key can't be changed, only replaced: delete it, then add the same key again with "Allow write access" ticked. This prints it:

   ```sh
   kubectl -n flux-system get secret flux-system -o jsonpath='{.data.identity\.pub}' | base64 -d
   ```

2. **Seal the registry login for Flux's namespace.** It's the same login as in `infrastructure/app-builds`, but a sealed file only opens in the namespace it was made for. From the infra repo root:

   ```sh
   (
     printf "registry user: "; read -r RU
     printf "registry password (not shown): "; read -rs RP; echo
     kubectl create secret docker-registry registry-login -n flux-system \
       --docker-server=registry.dawnfire.casa --docker-username="$RU" --docker-password="$RP" \
       --dry-run=client -o yaml \
       | kubeseal --format yaml > infrastructure/image-updates/registry-login.sealed.yaml
   )
   ```

## Pausing

```sh
flux suspend image update belt     # images still build; production stays where it is
flux resume image update belt      # moves to the newest image right away
```

The pause holds until you resume, through reconciles and reboots. Good before a long belt run: a deploy restarts belt and interrupts a run that is sending one request at a time.

## Rolling back

**Pause first.** Otherwise Flux sees the newest tag is missing and puts it back within minutes.

```sh
flux suspend image update belt
git pull && git log --oneline apps/belt      # find the "belt: old -> new" commit
git revert <that commit> && git push         # Flux deploys the old image in a minute or two
```

Then fix the app, push, and `flux resume image update belt` once the new image is built. To run some other version, set `newTag` to it instead of reverting.

Rolling belt back doesn't undo a migration. Its migrations only add, so older code should still run; if data is wrong, that's a dump restore (`apps/belt/README.md`).

## When something is wrong

- **The image didn't build:** Discord has `ImageBuildFailed`. See `infrastructure/app-builds`.
- **Built, but not deployed:** Discord gets `AutomaticDeploysStuck` after about 35 minutes. Sooner, by hand: `flux get images all`. The last column has the reason.
- **Deployed, but the new version doesn't start:** the usual pod alerts, after about 15 minutes, plus the app's own. All three apps stop the old pod before starting the new one, so the app is down until you roll back or push a fix. For belt, that includes a database change that fails.

## Switching an app on or off

Uncomment or comment its line in `kustomization.yaml`, and merge. Switch its build on first (`infrastructure/app-builds/repos`). Switched off, the tag stays as it is and is yours to edit again.

## Upgrading Flux

The two image controllers are extras that a plain `flux install` or `flux bootstrap` leaves out, which would remove them. Always pass `--components-extra=image-reflector-controller,image-automation-controller`. Renovate reads the list from the top of `gotk-components.yaml` and keeps them.

They use about 40 MB of memory while idle, measured on a test cluster.
