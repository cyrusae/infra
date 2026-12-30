# app-builds

Push to an app's `main` branch, and Tekton builds the image on Babbage and pushes it to `registry.dawnfire.casa`. That's where this folder stops. Putting the image into production is Flux's half, `infrastructure/image-updates`.

In this file "I" is Claude, who wrote it, and "you" is Cyrus.

## Words

- **Tekton**: runs pipelines as pods on the cluster. Installed by `infrastructure/tekton`.
- **Task**: a few steps, each in its own container, sharing one pod.
- **Pipeline**: Tasks in order. Ours is `release-image`.
- **PipelineRun**: one go at a Pipeline, for one commit. This is what you look at when a build fails.
- **EventListener**: a small web server that starts a PipelineRun when it's told something happened.

## What happens on a push

1. Flux checks each repo in `repos/` once a minute (a `GitRepository`).
2. If a file that matters changed, Flux sends an event to the listener, `el-app-builds`.
3. The listener starts a PipelineRun, named after the app: `belt-x7k2p`.
4. `choose-tag` looks in the registry. A commit that already has an image isn't built twice.
5. `build-image` clones the commit and has the BuildKit pod (`infrastructure/buildkit`) build and push it. That's the same builder and cache your own `docker buildx --builder babbage` uses, under the same CPU and memory limits.
6. `report-result` tells Alertmanager how it went.

**GitHub never calls the cluster.** Flux asks GitHub, so this needs no webhook, no tunnel route and no public address. The price is up to a minute of waiting. If the tunnel ever carries webhooks, a GitHub trigger can be added to `listener.yaml` and nothing else changes.

**Tags look like `20261228-111327-91d902f`**: when it was built (UTC), then the commit. Flux needs the time to know which is newest, because hashes don't sort. Skaffold's dev images are tagged with a bare commit, so they can't be mistaken for a release.

**A push that only touches docs builds nothing.** Each file in `repos/` lists what counts for that app.

## Pieces

| File | What it is |
|---|---|
| `repos/<app>.yaml` | one repo to watch, and which files in it matter |
| `repos/kustomization.yaml` | the on/off list |
| `pipeline/pipeline.yaml`, `pipeline/task-*.yaml` | the Pipeline and its three Tasks |
| `pipeline/flux-events.yaml` | sends Flux's "new commit" events to the listener |
| `pipeline/listener.yaml` | the listener, and the PipelineRun it makes |
| `pipeline/rbac.yaml` | what each part may do. The build may open a connection to the BuildKit pod, and nothing else |
| `pipeline/networkpolicy.yaml` | only Flux may call the listener |
| `pipeline/tidy-runs.yaml` | nightly, keeps the newest ten runs of each app |
| `pipeline/tidy-images.yaml`, `pipeline/tidy_images.py` | weekly, removes old images from the registry |
| `test_tidy_images.py` | checks the rule for which images stay |
| `pipeline/registry-login.sealed.yaml` | the registry login, sealed by you |
| `manual-run.yaml` | a run to start by hand; Flux doesn't apply it |

## Setup (once)

Seal the registry login for this namespace. From the infra repo root:

```sh
(
  printf "registry user: "; read -r RU
  printf "registry password (not shown): "; read -rs RP; echo
  kubectl create secret docker-registry registry-login -n app-builds \
    --docker-server=registry.dawnfire.casa --docker-username="$RU" --docker-password="$RP" \
    --dry-run=client -o yaml \
    | kubeseal --format yaml > infrastructure/app-builds/pipeline/registry-login.sealed.yaml
)
```

It's the login you gave `docker login registry.dawnfire.casa`. If you change the registry's password, seal this again.

## Watching a build

```sh
kubectl -n app-builds get pipelineruns --sort-by=.metadata.creationTimestamp
kubectl -n app-builds logs -l tekton.dev/pipelineRun=<name> --all-containers --prefix --tail=-1
```

With Tekton's own tool (`brew install tektoncd-cli`), `tkn pipelinerun logs -n app-builds --last -f` follows the newest one. Logs of deleted runs are in Grafana: `{namespace="app-builds"}`.

## When a build fails

Discord gets **ImageBuildFailed** with the app, the commit and the command for the log. Nothing is deployed, and the running version stays up. The alert clears when a later build of that app succeeds, or after a day.

- **The code was wrong:** push a fix.
- **Something else was wrong** (the registry was down, PyPI timed out): build the same commit again with `manual-run.yaml`. The command is at the top of that file.
- **You pushed and nothing happened at all:** Flux sends each event once, with a few retries, so a push can be missed if the listener was down for that minute. `manual-run.yaml` catches it up, and so does your next push. `flux get sources git` shows the commit Flux last saw.

## Switching an app on or off

Uncomment or comment its line in `repos/kustomization.yaml`, and merge. Switching on builds the current `main` right away. In production, its line in `infrastructure/image-updates/kustomization.yaml` decides whether that image is deployed.

**To add an app**, copy a file in `repos/`. Its name has to be the GitHub repo's name and the image's name, the repo has to be public, and its Dockerfile has to be at the top of the repo. A private repo would need a deploy key here and in the clone step.

**Before switching an app on, check that what production runs is on `main`.** Only `main` gets built, so a version released from another branch would be replaced by older code. With the commit from `newTag` in `apps/<app>/kustomization.yaml`, and the app's repo beside this one:

```sh
git -C ../belt fetch origin && git -C ../belt merge-base --is-ancestor 8624de0 origin/main && echo "on main"
```

On Dec 28 all three were.

## Cleaning up old images

Sundays at 4:50 AM, `tidy-images` removes old images from the registry. It keeps five per app in total, and fills the five places in this order:

1. the newest image
2. any in use: a workload on the cluster refers to it (running or scaled to zero), or this repo's YAML, Terraform or JSON names it, on `main` or as something an open pull request adds
3. the second newest, the third newest, and so on

An image in use always stays, even if that makes more than five. To keep more or fewer, change `KEEP` in `pipeline/tidy-images.yaml`.

Skaffold's builds count too, so after a long evening of them the older releases may be gone. To go back to one of those, build its commit again with `manual-run.yaml`.

It also clears builds whose tag was reused, which is what every save under `skaffold dev` leaves behind.

If it can't read the registry, the cluster or GitHub, or an image it means to keep is already damaged, it stops with nothing removed. GitHub allows about four runs an hour, so a fifth stops with "rate limit exceeded".

**It starts as a dry run**: it prints what it would remove, and removes nothing. To switch it on:

1. `terraform apply` in `terraform/11-registry`. The registry is down for a few seconds.
2. Look at what would go:

   ```sh
   kubectl -n app-builds create job --from=cronjob/tidy-images look
   kubectl -n app-builds wait --for=condition=complete job/look --timeout=5m
   kubectl -n app-builds logs job/look
   kubectl -n app-builds delete job look
   ```

3. If you agree with the list, set `DRY_RUN` to `"no"` in `pipeline/tidy-images.yaml` and merge. The first cleanup is the next Sunday, or right away with the same commands.

Once it's on, those commands remove images. This looks without removing:

```sh
kubectl -n app-builds create job --from=cronjob/tidy-images look --dry-run=client -o yaml \
  | kubectl set env --local -f - DRY_RUN=yes -o yaml | kubectl create -f -
```

**Freeing the space needs a restart.** Removing a tag only hides the image. The registry's own sweep is what empties the disk, and a push that lands during it could lose layers. So `tidy-images` waits for Tekton builds to finish, then restarts the registry, which sweeps before it opens (`terraform/11-registry`). A push from Ariel in those few seconds fails and can be repeated. Afterwards it checks that every image it kept still has all its parts.

**When a run fails**, Discord gets `KubeJobFailed` for `tidy-images-...`, and the log is in Grafana: `{namespace="app-builds",container="tidy"}`. `RegistryCleanupOverdue` means there hasn't been a good run in nine days. A registry volume over 80% full has its own alert, `VolumeOver80PercentFull`.

To remove one tag by hand:

```sh
curl -u dawnfire -X DELETE https://registry.dawnfire.casa/v2/belt/manifests/<tag>
```

## Costs

- **Memory:** about 100 MB while idle, measured on a test cluster: Tekton's five controllers and the listener. Two more that nothing here uses are kept at zero.
- **Registry space:** each release adds an image, and `tidy-images` removes old ones once it's switched on (above). An unchanged layer is stored once, so a release that only changes code adds little. The volume is `registry-data`, 20Gi.
- **Trust:** Tekton's controllers can start pods in any namespace. That's how Tekton works, but it means whoever can create a PipelineRun can run things on the cluster. Today that's you, Flux and the listener.
