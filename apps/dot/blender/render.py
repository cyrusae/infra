"""Render with Blender on the homelab's GPU, from Dot's shell.

  python /opt/blender/render.py scene.py [other files] [-o out] [--minutes 60] [--wait 10]
  python /opt/blender/render.py --id JOB [-o out] [--wait 10]      pick up a render
  python /opt/blender/render.py --id JOB --stop

scene.py uses `bpy` (Blender 5.2) and writes what it makes to the folder out/. Other
files it needs, like a .blend or a texture, are sent along and sit beside it. It needs
only the standard library.

A long render outlives a turn: when --wait is up this prints the job's id, and the
render carries on. Exit code 0 is finished, 1 is failed, 2 is still going.
"""

import argparse
import json
import os
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

# The Service's address, set by Kubernetes: this pod has no DNS. No proxy either, since
# that only leads to websites.
URL = f"http://{os.environ.get('DOT_BLENDER_SERVICE_HOST', '')}:8080/jobs"
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def call(path: str = "", **kwargs):
    if "DOT_BLENDER_SERVICE_HOST" not in os.environ:
        sys.exit("Blender isn't set up here yet.")
    try:
        return opener.open(urllib.request.Request(URL + path, **kwargs), timeout=300)
    except urllib.error.HTTPError as e:
        sys.exit(f"Blender refused that: {json.load(e).get('error', e)}")
    except OSError as e:
        sys.exit(f"The render pod isn't answering ({e}). It may be switched off; ask Cyrus.")


def send(files: list[str], minutes: float) -> str:
    names = [Path(f).name for f in files]
    if len(set(names)) < len(names):
        sys.exit("Two of those files have the same name, and they'd land in one folder.")
    with tempfile.TemporaryFile() as packed:
        with tarfile.open(fileobj=packed, mode="w") as tar:
            for file, name in zip(files, names):
                tar.add(file, name)
        size = packed.tell()
        packed.seek(0)
        started = json.load(call(
            f"?script={urllib.request.quote(names[0])}&minutes={minutes:g}", data=packed, method="POST",
            headers={"Content-Length": str(size), "Content-Type": "application/x-tar"},
        ))
    ahead = f", behind {started['ahead']} other(s)" if started["ahead"] else ""
    print(f"Job {started['id']}{ahead}", flush=True)
    return started["id"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="*", help="the scene script, then anything it needs")
    parser.add_argument("-o", "--out", default="out", help="where the results go")
    parser.add_argument("--minutes", type=float, default=60, help="stop the render after this long (up to 360)")
    parser.add_argument("--wait", type=float, default=10, help="minutes to wait here for it")
    parser.add_argument("--id", help="a render started earlier")
    parser.add_argument("--stop", action="store_true")
    args = parser.parse_args()
    if bool(args.files) == bool(args.id):
        parser.error("give a scene script, or --id for a render started earlier")

    job = args.id or send(args.files, args.minutes)
    if args.stop:
        call(f"/{job}", method="DELETE")
        print("Stopped.")
        return 0

    until = time.monotonic() + args.wait * 60
    while (report := json.load(call(f"/{job}")))["state"] in ("waiting", "running"):
        if time.monotonic() >= until:
            last = report["log"].strip().splitlines()[-1:]
            print(f"Still {report['state']} after {report['seconds']}s: {''.join(last)}")
            print(f"Pick it up with --id {job}")
            return 2
        time.sleep(2)

    if report["files"]:
        with tarfile.open(fileobj=call(f"/{job}/files"), mode="r|") as tar:
            tar.extractall(args.out, filter="data")
    if report["state"] != "done":
        print(report["log"])
        print(f"{report['state']}: {report['why']}")
    for file in report["files"]:
        print(f"{Path(args.out, file['name'])}  {file['bytes'] / 1024:,.0f} KB")
    if report["state"] == "done":
        print(f"Took {report['seconds']}s")
    return 0 if report["state"] == "done" else 1


if __name__ == "__main__":
    sys.exit(main())
