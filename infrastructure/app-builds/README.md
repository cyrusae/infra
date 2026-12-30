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
| `pipeline/registry-login.sealed.yaml` | the registry login, sealed by you |
| `manual-run.yaml` | a run to start by hand; Flux doesn't apply it |
| `dot/` | Dot's own pipeline, which asks on Discord before anything goes live |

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

## Costs

- **Memory:** about 100 MB while idle, measured on a test cluster: Tekton's five controllers and the listener. Two more that nothing here uses are kept at zero.
- **Registry space:** each release adds an image, and nothing deletes old ones. An unchanged layer is stored once, so a release that only changes code adds little. Check on it now and then: the volume is `registry-data`, 20Gi.
- **Trust:** Tekton's controllers can start pods in any namespace. That's how Tekton works, but it means whoever can create a PipelineRun can run things on the cluster. Today that's you, Flux and the listener.
