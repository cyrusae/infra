"""Remove old images from the registry. Run weekly by tidy-images.yaml.

What stays, per app, is KEEP images in total. Places go in this order:
  1. the newest image
  2. any in use: a workload on the cluster refers to it, running or scaled to
     zero, or infra names it, on main or as something an open pull request adds
  3. the second newest, the third, and so on

One in use always stays, even if that makes more than KEEP.

Everything is read before anything is removed, so if any of those can't be
checked, the run stops with the registry as it was.

Removing a tag frees no space. For that the registry has to sweep its disk, which
is only safe while nothing can push. So at the end this restarts the registry,
and the restart does the sweep before the registry opens (terraform/11-registry).
"""

import base64
import io
import json
import os
import re
import ssl
import sys
import tarfile
import time
import urllib.error
import urllib.request
from collections import namedtuple
from datetime import datetime, timezone

HOST = "registry.dawnfire.casa"  # as written in image references
REGISTRY = os.environ.get("REGISTRY_URL", "http://registry.dawnfire.svc:5000")
KUBERNETES = os.environ.get("KUBERNETES_URL", "https://kubernetes.default.svc")
GITHUB_API = os.environ.get("GITHUB_API_URL", "https://api.github.com")
GITHUB_FILES = os.environ.get("GITHUB_FILES_URL", "https://codeload.github.com")
INFRA = "cyrusae/infra"
KEEP = int(os.environ.get("KEEP", "5"))
DRY_RUN = os.environ.get("DRY_RUN", "yes") != "no"
SERVICE_ACCOUNT = "/var/run/secrets/kubernetes.io/serviceaccount"
LOGIN = os.environ.get("LOGIN_FILE", "/registry-login/config.json")

CLEAN_UP = "dawnfire.casa/clean-up"  # the annotation that asks for a sweep
RELEASE = re.compile(r"^(\d{8}-\d{6})-[0-9a-f]{7,}$")
MANIFESTS = ", ".join(
    [
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    ]
)

# One tag. `parts` is everything it needs: {(manifests or blobs, digest): size}.
Image = namedtuple("Image", "app tag digest made parts")


class Problem(Exception):
    """Something couldn't be checked or done. Ends the run."""


def fetch(url, method="GET", body=None, headers=None, context=None):
    """One HTTP request: (body, headers). Reads are tried three times."""
    for attempt in (1, 2, 3):
        try:
            request = urllib.request.Request(url, body, headers or {}, method=method)
            with urllib.request.urlopen(request, timeout=60, context=context) as reply:
                return reply.read(), reply.headers
        except (urllib.error.URLError, OSError) as error:
            code = getattr(error, "code", 0)
            if 400 <= code < 500 or method not in ("GET", "HEAD") or attempt == 3:
                raise
            time.sleep(5 * attempt)


# --- The registry ---


def registry(path, method="GET", body=None, headers=None):
    with open(LOGIN) as file:
        logins = json.load(file)["auths"]
    login = logins[HOST]
    basic = login.get("auth") or base64.b64encode(
        f"{login['username']}:{login['password']}".encode()
    ).decode()
    headers = {"Accept": MANIFESTS, **(headers or {}), "Authorization": f"Basic {basic}"}
    return fetch(f"{REGISTRY}{path}", method, body, headers)


def registry_list(path, key):
    """A list the registry may hand out in pages."""
    found = []
    while path:
        body, headers = registry(path)
        found += json.loads(body)[key] or []
        more = re.match(r"<([^>]+)>", headers.get("Link", ""))
        path = more and re.sub(r"^https?://[^/]+", "", more[1])
    return found


def read_image(app, tag):
    """Follow a tag to everything it needs. buildx pushes an index that points at
    the image and at a note on how it was built; Tekton pushes just the image."""
    body, headers = registry(f"/v2/{app}/manifests/{tag}")
    manifest, digest, size = json.loads(body), headers["Docker-Content-Digest"], len(body)
    parts, made = {("manifests", digest): size}, []

    def read(kind, part):
        """The part's contents. A missing one is noticed later, by damaged()."""
        try:
            return json.loads(registry(f"/v2/{app}/{kind}/{part}")[0])
        except urllib.error.HTTPError as error:
            if error.code != 404:
                raise
            return {}

    waiting = [manifest]
    while waiting:
        manifest = waiting.pop()
        for child in manifest.get("manifests", []):
            parts["manifests", child["digest"]] = child["size"]
            waiting.append(read("manifests", child["digest"]))
        for part in [manifest.get("config"), *manifest.get("layers", [])]:
            if part:
                parts["blobs", part["digest"]] = part["size"]
        if "config" in manifest:
            made.append(read("blobs", manifest["config"]["digest"]).get("created") or "")
        for layer in manifest.get("layers", []):
            if layer.get("mediaType") == "application/vnd.in-toto+json":
                made.append(build_finished(read("blobs", layer["digest"])))
    return Image(app, tag, digest, made_at(tag, max(made, default="")), parts)


def build_finished(note):
    """When a build ended, from buildx's note on it. The image's own date isn't
    enough: if every layer came from the cache, it's the date of the first build
    that made them, so a new push can look like the oldest."""
    said = note.get("predicate") or {}
    about = (said.get("runDetails") or {}).get("metadata") or said.get("metadata") or {}
    return about.get("finishedOn") or about.get("buildFinishedOn") or ""


def made_at(tag, created):
    """When an image was made: the time in Tekton's tag, or else the latest time
    the builder wrote in it. None if neither says."""
    release = RELEASE.match(tag)
    if release:
        return datetime.strptime(release[1], "%Y%m%d-%H%M%S").replace(tzinfo=timezone.utc)
    try:
        made = datetime.fromisoformat(created[:19]).replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    # Builders that want repeatable output write 1970, or the year 1.
    return made if made.year > 2000 else None


def read_registry():
    images = []
    for app in registry_list("/v2/_catalog", "repositories"):
        try:
            tags = registry_list(f"/v2/{app}/tags/list", "tags")
        except urllib.error.HTTPError as error:
            if error.code != 404:  # 404: an app whose last tag is gone
                raise
            continue
        images += [read_image(app, tag) for tag in tags]
    if not images:
        raise Problem("the registry says it holds no images, which can't be right")
    return images


def damaged(images):
    """Which of these images the registry doesn't have every part of."""
    there = {}
    for image in images:
        for kind, digest in image.parts:
            part = image.app, kind, digest
            if part not in there:
                try:
                    registry(f"/v2/{image.app}/{kind}/{digest}", "HEAD")
                    there[part] = True
                except urllib.error.HTTPError as error:
                    if error.code != 404:
                        raise
                    there[part] = False
    return {
        f"{image.app}:{image.tag}"
        for image in images
        if not all(there[(image.app, *part)] for part in image.parts)
    }


# --- The cluster ---


def kubernetes(path, method="GET", body=None):
    headers = {"Content-Type": "application/merge-patch+json"}
    context = None
    if KUBERNETES.startswith("https:"):
        with open(f"{SERVICE_ACCOUNT}/token") as file:
            headers["Authorization"] = f"Bearer {file.read()}"
        context = ssl.create_default_context(cafile=f"{SERVICE_ACCOUNT}/ca.crt")
    return json.loads(fetch(f"{KUBERNETES}{path}", method, body, headers, context)[0])


def image_fields(thing):
    """Every image a Kubernetes object names: containers, the exact image a pod
    got, and images mounted as folders."""
    if isinstance(thing, dict):
        for key, value in thing.items():
            if key in ("image", "imageID", "reference") and isinstance(value, str):
                yield value
            else:
                yield from image_fields(value)
    elif isinstance(thing, list):
        for value in thing:
            yield from image_fields(value)


def split_reference(reference):
    """registry.dawnfire.casa/belt:abc@sha256:... -> (belt, abc, sha256:...)"""
    match = re.fullmatch(
        rf"{re.escape(HOST)}/([^:@]+)(?::([^@]+))?(?:@(sha256:[0-9a-f]{{64}}))?", reference
    )
    if not match:
        return None
    app, tag, digest = match.groups()
    return app, tag or (None if digest else "latest"), digest


def images_in_use():
    """{(app, tag or digest): who uses it}. Old ReplicaSets are left out on purpose:
    each Deployment keeps ten, and none of them runs anything."""
    used = {}
    for path in (
        "/api/v1/pods",
        "/apis/apps/v1/deployments",
        "/apis/apps/v1/statefulsets",
        "/apis/apps/v1/daemonsets",
        "/apis/batch/v1/cronjobs",
        "/apis/batch/v1/jobs",
    ):
        for item in kubernetes(path)["items"]:
            who = f"{item['metadata']['namespace']}/{item['metadata']['name']}"
            for reference in image_fields([item["spec"], item.get("status")]):
                found = split_reference(reference)
                if found:
                    app, tag, digest = found
                    for name in filter(None, (tag, digest)):
                        used.setdefault((app, name), who)
    if not used:
        raise Problem("nothing on the cluster uses this registry, which can't be right")
    return used


def running_builds():
    path = "/apis/tekton.dev/v1/namespaces/app-builds/pipelineruns"
    return [
        run["metadata"]["name"]
        for run in kubernetes(path)["items"]
        if not run.get("status", {}).get("completionTime")
    ]


def wait_for_builds():
    deadline = time.time() + 40 * 60  # a build is stopped after 35
    while builds := running_builds():
        if time.time() > deadline:
            raise Problem(f"still building after 40 minutes: {', '.join(builds)}")
        print(f"Waiting for a build to finish: {', '.join(builds)}", flush=True)
        time.sleep(20)


# --- infra on GitHub ---


def words_in_tree(ref):
    """Every word in infra's YAML, Terraform and JSON at one commit. Looking for a
    tag anywhere, not only after `newTag:`, can keep an image too many but can't
    miss a pin that's written some other way."""
    words = set()
    body, _ = fetch(f"{GITHUB_FILES}/{INFRA}/tar.gz/{ref}")
    with tarfile.open(fileobj=io.BytesIO(body), mode="r:gz") as files:
        for member in files:
            if member.isfile() and member.name.endswith((".yaml", ".yml", ".tf", ".json")):
                text = files.extractfile(member).read().decode(errors="replace")
                for word in re.findall(r"sha256:[0-9a-f]{64}|\w[\w.-]*", text):
                    words |= {word, word.rstrip(".-")}
    return words


def words_in_infra():
    """{word: where}, for main and for what each open pull request adds. A branch
    also carries the tags main had when it was made, and those don't count."""
    words = dict.fromkeys(words_in_tree("refs/heads/main"), "infra main")
    body, _ = fetch(f"{GITHUB_API}/repos/{INFRA}/pulls?state=open&per_page=100")
    trees = {}
    for pull in json.loads(body):
        head = pull["head"]["sha"]
        # Page 2 leaves out the list of changed files, which can be huge.
        body, _ = fetch(f"{GITHUB_API}/repos/{INFRA}/compare/main...{head}?per_page=1&page=2")
        start = json.loads(body)["merge_base_commit"]["sha"]
        if start not in trees:
            trees[start] = words_in_tree(start)
        for word in words_in_tree(head) - trees[start]:
            words.setdefault(word, f"infra PR #{pull['number']}")
    return words


# --- Deciding ---


def held_tag(digest):
    return f"in-use-{digest[7:19]}"


def decide(images, used, words, keep=KEEP):
    """What happens to each tag: {(app, tag): reason to keep it, or None}."""
    decisions = {}
    for app in sorted({image.app for image in images}):
        mine = [image for image in images if image.app == app]
        for image in mine:
            who = used.get((app, image.tag)) or used.get((app, image.digest))
            where = words.get(image.tag) or words.get(image.digest)
            decisions[app, image.tag] = (
                (who and f"used by {who}")
                or (where and f"named in {where}")
                or (None if image.made else "no date on it, so I can't tell its age")
            )
        # Tags that hold an old image in place (held_tag) are never "the newest".
        dated = [i for i in mine if i.made and i.tag != held_tag(i.digest)]
        dated.sort(key=lambda image: image.made, reverse=True)
        # By digest, because two tags on one image take one place.
        places = {i.digest for i in mine if i.made and decisions[app, i.tag]}
        places |= {image.digest for image in dated[:1]}
        for image in dated:
            if image.digest in places or len(places) < keep:
                places.add(image.digest)
                key = app, image.tag
                decisions[key] = decisions[key] or (
                    "the newest" if image.digest == dated[0].digest else "one of the newest"
                )
    return decisions


def images_without_a_tag(images, decisions, used):
    """Images in use by digest alone, because their tag was reused for a newer
    build. The sweep removes whatever has no tag, so these need one."""
    safe = {
        (image.app, digest)
        for image in images
        if decisions[image.app, image.tag]
        for _, digest in image.parts
    }
    return sorted(
        (app, name) for app, name in used if name.startswith("sha256:") and (app, name) not in safe
    )


def megabytes(images):
    parts = {}
    for image in images:
        parts.update(image.parts)
    return sum(parts.values()) / 1e6


def report(images, decisions):
    print("Times are UTC.\n")
    for image in sorted(images, key=lambda i: (i.app, i.made.timestamp() if i.made else 0)):
        reason = decisions[image.app, image.tag]
        made = image.made.strftime("%Y-%m-%d %H:%M") if image.made else "unknown date   "
        print(f"{'keep  ' if reason else 'REMOVE'}  {made}  {image.app}:{image.tag}"
              f"{'  (' + reason + ')' if reason else ''}")
    kept = [image for image in images if decisions[image.app, image.tag]]
    print(f"\n{len(images) - len(kept)} of {len(images)} tags to remove, "
          f"about {megabytes(images) - megabytes(kept):.0f} of {megabytes(images):.0f} MB.")
    print("Builds whose tag was reused also go. They can't be listed from here.")


# --- Doing ---


def check_registry_can_sweep():
    deployment = kubernetes("/apis/apps/v1/namespaces/dawnfire/deployments/registry")["spec"]
    first = deployment["template"]["spec"].get("initContainers", [])
    if deployment["strategy"]["type"] != "Recreate" or not any(
        container["name"] == "clean-up" for container in first
    ):
        raise Problem("the registry isn't set up for this yet: apply terraform/11-registry")


def hold(app, digest):
    """Give an image that has no tag one, so that the sweep leaves it."""
    try:
        body, headers = registry(f"/v2/{app}/manifests/{digest}")
    except urllib.error.HTTPError as error:
        if error.code != 404:
            raise
        print(f"{app}@{digest} is in use, but was already gone from the registry")
        return []
    kind = {"Content-Type": headers["Content-Type"]}
    registry(f"/v2/{app}/manifests/{held_tag(digest)}", "PUT", body, kind)
    print(f"tagged {app}:{held_tag(digest)}, which is in use but had no tag")
    return [read_image(app, held_tag(digest))]


def sweep():
    """Restart the registry, which sweeps before it opens. Returns what it said."""
    asked = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = "/apis/apps/v1/namespaces/dawnfire/deployments/registry"
    patch = {"spec": {"template": {"metadata": {"annotations": {CLEAN_UP: asked}}}}}
    print("\nRestarting the registry to free the space", flush=True)
    kubernetes(path, "PATCH", json.dumps(patch).encode())
    deadline = time.time() + 15 * 60
    while time.time() < deadline:
        time.sleep(3)
        for pod in kubernetes("/api/v1/namespaces/dawnfire/pods?labelSelector=app%3Dregistry")["items"]:
            if pod["metadata"].get("annotations", {}).get(CLEAN_UP) != asked:
                continue
            status = pod.get("status", {})
            ready = any(c["type"] == "Ready" and c["status"] == "True"
                        for c in status.get("conditions", []))
            for container in status.get("initContainerStatuses", []):
                ended = container["state"].get("terminated")
                if container["name"] == "clean-up" and ended and ready:
                    return ended.get("message", "").strip()
    raise Problem("the registry isn't back after 15 minutes: kubectl -n dawnfire get pods")


def main():
    if not DRY_RUN:
        check_registry_can_sweep()
        wait_for_builds()
    images = read_registry()
    used = images_in_use()
    words = words_in_infra()
    if not any(image.tag in words for image in images):
        raise Problem("infra names none of the images here, which can't be right")
    decisions = decide(images, used, words)
    untagged = images_without_a_tag(images, decisions, used)
    report(images, decisions)
    for app, digest in untagged:
        print(f"{app}@{digest} is in use by {used[app, digest]} but has no tag; it gets one")
    kept = [image for image in images if decisions[image.app, image.tag]]
    if broken := damaged(kept):
        # The sweep would take what is left of them.
        raise Problem(f"parts of these are missing: {', '.join(sorted(broken))}. "
                      "Push each one again, or delete its tag")
    if DRY_RUN:
        print("\nThis was a dry run. Nothing was removed.")
        return

    print()
    for app, digest in untagged:
        kept += hold(app, digest)
    for (app, tag), reason in decisions.items():
        if not reason:
            registry(f"/v2/{app}/manifests/{tag}", "DELETE")
            print(f"removed {app}:{tag}", flush=True)
    wait_for_builds()
    said = sweep()
    print(said or "the registry didn't say how it went")
    if not said.startswith("swept"):
        raise Problem("the old tags are gone, but the space wasn't freed")
    if broken := damaged(kept):
        raise Problem(f"the sweep damaged images that should have stayed: "
                      f"{', '.join(sorted(broken))}. Push each one again")
    print(f"Checked the {len(kept)} images that stayed: all whole")


if __name__ == "__main__":
    try:
        main()
    except (Problem, urllib.error.URLError, OSError, KeyError, ValueError) as error:
        where = getattr(error, "url", "")
        sys.exit(f"\nStopped: {type(error).__name__}: {error} {where}")
