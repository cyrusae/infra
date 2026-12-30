"""Dot's render pod: takes scenes, runs them in Blender one at a time, keeps the results.

  POST   /jobs?script=scene.py&minutes=60   the files, as a tar. Answers {"id": ...}
  GET    /jobs/<id>                         how it's going, and the end of its log
  GET    /jobs/<id>/files                   what it left in out/, as a tar
  DELETE /jobs/<id>                         stop it and forget it

A scene script can run anything, so this pod is as untrusted as Dot's own shell: it
holds no passwords, and the NetworkPolicy lets it start no connections at all.
"""

import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tarfile
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(os.environ.get("JOBS", "/jobs"))
RUNNER = Path(__file__).with_name("run_scene.py")
MAX_UPLOAD = 1024**3
MAX_UNPACKED = 2 * 1024**3
MAX_MINUTES = 6 * 60
MAX_WAITING = 10
KEEP = 10  # finished jobs, newest first
KEEP_HOURS = 48
LOG_TAIL = 6000


class Refused(Exception):
    def __init__(self, status: int, reason: str):
        super().__init__(reason)
        self.status = status


class Job:
    def __init__(self, script: str, minutes: float):
        self.id = secrets.token_hex(4)
        self.folder = ROOT / self.id
        self.script, self.minutes = script, minutes
        self.state = "waiting"  # then running, then done, failed or stopped
        self.why = ""
        self.started = self.ended = None
        self.process = None

    def files(self) -> list[Path]:
        out = self.folder / "work" / "out"
        return sorted(p for p in out.rglob("*") if p.is_file() and not p.is_symlink())

    def report(self) -> dict:
        try:
            with open(self.folder / "log", "rb") as log:
                log.seek(max(0, log.seek(0, os.SEEK_END) - LOG_TAIL))
                tail = log.read().decode(errors="replace")
        except FileNotFoundError:
            tail = ""
        seconds = round((self.ended or time.time()) - self.started) if self.started else 0
        out = self.folder / "work" / "out"
        return {
            "id": self.id, "state": self.state, "why": self.why, "seconds": seconds, "log": tail,
            "files": [{"name": str(p.relative_to(out)), "bytes": p.stat().st_size} for p in self.files()],
        }


jobs: dict[str, Job] = {}
queue: deque[Job] = deque()
changed = threading.Condition()


def unpack(stream, size: int, target: Path) -> None:
    """The upload, a piece at a time. Tar's own filter refuses paths that lead outside."""
    total = 0
    body = _Limited(stream, size)
    try:
        with tarfile.open(fileobj=body, mode="r|*") as tar:
            for member in tar:
                total += member.size
                if total > MAX_UNPACKED:
                    raise Refused(413, "the files are over 2 GB unpacked")
                tar.extract(member, target, filter="data")
    except (tarfile.TarError, EOFError) as e:
        raise Refused(400, f"couldn't unpack that: {e}") from e


class _Limited:
    """The request's body and nothing after it."""

    def __init__(self, stream, left: int):
        self.stream, self.left = stream, left

    def read(self, size: int = -1) -> bytes:
        data = self.stream.read(min(self.left, size if size >= 0 else self.left))
        self.left -= len(data)
        return data


def run(job: Job) -> None:
    work = job.folder / "work"
    with open(job.folder / "log", "wb") as log:
        with changed:
            if job.state != "waiting":  # stopped just before its turn
                job.ended = time.time()
                return
            # Its own process group, so stopping it also stops what it started.
            job.process = subprocess.Popen(
                [sys.executable, "-u", str(RUNNER), job.script], cwd=work,
                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
            )
            job.state, job.started = "running", time.time()
        try:
            code = job.process.wait(job.minutes * 60)
        except subprocess.TimeoutExpired:
            code = None
        kill(job)
        with changed:
            job.ended = time.time()
            if job.state == "running":
                job.state = "done" if code == 0 else "failed"
                if code is None:
                    job.why = f"stopped at its limit of {job.minutes:g} minutes"
                elif code < 0:
                    job.why = f"Blender was killed ({signal.Signals(-code).name}), most likely a crash or not enough memory"
                elif code:
                    job.why = "the script stopped with an error; see the log"
                elif not job.files():
                    job.state, job.why = "failed", "the script ran but left nothing in out/"


def kill(job: Job) -> None:
    try:
        os.killpg(job.process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    job.process.wait()


def tidy() -> None:
    """Forget the oldest finished jobs. Dot keeps what she wants when she fetches it."""
    with changed:
        ended = sorted((j for j in jobs.values() if j.ended), key=lambda j: j.ended, reverse=True)
        old = [j for n, j in enumerate(ended) if n >= KEEP or j.ended < time.time() - KEEP_HOURS * 3600]
        for job in old:
            del jobs[job.id]
    for job in old:
        shutil.rmtree(job.folder, ignore_errors=True)


def worker() -> None:
    while True:
        with changed:
            while not queue:
                changed.wait()
            job = queue.popleft()
        try:
            run(job)
        except Exception as e:  # one bad job mustn't end the queue
            job.state, job.why, job.ended = "failed", f"couldn't start: {e}", time.time()
        print(f"{job.id} {job.state} {job.why}", flush=True)
        tidy()


class Handler(BaseHTTPRequestHandler):
    timeout = 120

    def do_GET(self):
        self.answer(self.get)

    def do_POST(self):
        self.answer(self.post)

    def do_DELETE(self):
        self.answer(self.delete)

    def answer(self, action) -> None:
        self.url = urlsplit(self.path)
        self.parts = self.url.path.strip("/").split("/")
        try:
            reply = action()
        except Refused as e:
            self.close_connection = True  # there may be an unread upload
            self.send_json({"error": str(e)}, e.status)
        else:
            if reply is not None:
                self.send_json(reply)

    def job(self) -> Job:
        job = jobs.get(self.parts[1]) if self.parts[0] == "jobs" and len(self.parts) > 1 else None
        if job is None:
            raise Refused(404, "no such job. They're forgotten after two days, and when this pod "
                               "restarts (running out of memory does that)")
        return job

    def get(self) -> dict | None:
        if self.parts == ["healthz"]:
            return {"ok": True}
        if self.parts == ["jobs"]:
            return {"jobs": [{"id": j.id, "state": j.state, "script": j.script} for j in list(jobs.values())]}
        job = self.job()
        if self.parts[2:] == ["files"]:
            return self.send_files(job)
        return job.report()

    def post(self) -> dict:
        if self.parts != ["jobs"]:
            raise Refused(404, "nothing here")
        query = {k: v[-1] for k, v in parse_qs(self.url.query).items()}
        script = query.get("script", "")
        if not re.fullmatch(r"[\w.-]+\.py", script) or script.startswith((".", "-")):
            raise Refused(400, "script should be the name of a .py file at the top of the upload")
        try:
            minutes = float(query.get("minutes", 60))
        except ValueError:
            minutes = 0
        if not 0 < minutes <= MAX_MINUTES:
            raise Refused(400, f"minutes should be a number up to {MAX_MINUTES}")
        size = int(self.headers.get("Content-Length") or 0)
        if not 0 < size <= MAX_UPLOAD:
            raise Refused(413, "the upload should be a tar of up to 1 GB")
        if len(queue) >= MAX_WAITING:
            raise Refused(429, f"{MAX_WAITING} renders are already waiting")

        job = Job(script, minutes)
        work = job.folder / "work"
        try:
            work.mkdir(parents=True)
            unpack(self.rfile, size, work)
            (work / "out").mkdir(exist_ok=True)
            if not (work / script).is_file():
                raise Refused(400, f"there's no {script} in the upload")
        except BaseException:
            shutil.rmtree(job.folder, ignore_errors=True)
            raise
        with changed:
            jobs[job.id] = job
            queue.append(job)
            changed.notify()
            return {"id": job.id, "ahead": sum(j.state in ("waiting", "running") for j in jobs.values()) - 1}

    def delete(self) -> dict:
        job = self.job()
        with changed:
            if job in queue:
                queue.remove(job)
                job.ended = time.time()
            if job.state in ("waiting", "running"):
                job.state = "stopped"
                if job.process:
                    kill(job)
            else:  # finished already, so there's only its files to clear out
                jobs.pop(job.id, None)
                shutil.rmtree(job.folder, ignore_errors=True)
        return {"id": job.id, "state": "stopped"}

    def send_files(self, job: Job) -> None:
        out = job.folder / "work" / "out"
        self.send_response(200)
        self.send_header("Content-Type", "application/x-tar")
        self.end_headers()
        with tarfile.open(fileobj=self.wfile, mode="w|") as tar:
            for path in job.files():
                tar.add(path, path.relative_to(out), recursive=False)

    def send_json(self, body: dict, status: int = 200) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_request(self, code="-", size="-"):
        if self.command != "GET":  # not every health check and "how's it going"
            super().log_request(code, size)


if __name__ == "__main__":
    # Jobs don't outlive this process, so neither should their files.
    ROOT.mkdir(parents=True, exist_ok=True)
    for left in ROOT.iterdir():
        shutil.rmtree(left, ignore_errors=True)
    threading.Thread(target=worker, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
