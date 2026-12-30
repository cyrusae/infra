#!/usr/bin/env bash
# Downloads the Tekton release files in this folder. They are Tekton's own,
# unedited: change what they do in kustomization.yaml, never in them.
#
# To upgrade: change a version below (Renovate opens that PR), run this script
# from anywhere, and commit what it changed.
set -euo pipefail
cd "$(dirname "$0")"

# Stay on long-term-support minors, which get fixes for a year. Pipelines marks
# them in https://github.com/tektoncd/pipeline/blob/main/releases.md; every
# Triggers minor is one.
# renovate: datasource=github-releases depName=tektoncd/pipeline
PIPELINES_VERSION="v1.18.2"
# renovate: datasource=github-releases depName=tektoncd/triggers
TRIGGERS_VERSION="v0.38.1"

fetch() { # <repo> <version> <file in the release> <file here>
  curl -fsSL -o "$4" "https://github.com/tektoncd/$1/releases/download/$2/$3"
  echo "$4: $1 $2"
}

fetch pipeline "$PIPELINES_VERSION" release.yaml      pipelines.yaml
fetch triggers "$TRIGGERS_VERSION"  release.yaml      triggers.yaml
fetch triggers "$TRIGGERS_VERSION"  interceptors.yaml interceptors.yaml
