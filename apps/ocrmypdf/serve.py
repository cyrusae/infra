"""Take a PDF over HTTP, run OCRmyPDF on it, and give the result back.

  PUT  /<any name>       send a PDF, wait, get the searchable PDF as the answer
  POST /jobs             send a PDF, get {"id": ...} straight away
  GET  /jobs/<id>        how it's going
  GET  /jobs/<id>/pdf    the result, for KEEP_HOURS
  GET  /                 a page that does the above, for the phone

The options, as ?lang=spa&mode=redo&straighten=1, are in OPTIONS below.

One PDF at a time, in the order they arrive. Files live on the pod's scratch
space, so a restart drops the queue and any result nobody has fetched.
"""

import json
import os
import re
import secrets
import select
import shutil
import signal
import socket
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

WORK = Path(os.environ.get("WORK_DIR", "/work"))
PAGE = Path(__file__).with_name("index.html")
PORT = int(os.environ.get("PORT", "8000"))
DEFAULT_LANG = os.environ.get("DEFAULT_LANG", "eng+spa")
MAX_UPLOAD = int(os.environ.get("MAX_UPLOAD_MB", "200")) * 1024**2
MAX_STORED = int(os.environ.get("MAX_STORED_MB", "2048")) * 1024**2
# What each of OCRmyPDF's processes may use. Without it, one gigantic page would
# use up the pod's memory, and Kubernetes would restart the pod, queue and all.
# Kept under the pod's own limit in deployment.yaml. A Letter page at 600 dpi fits.
JOB_MEMORY_KB = int(os.environ.get("JOB_MEMORY_MB", "1500")) * 1024
MAX_QUEUE = int(os.environ.get("MAX_QUEUE", "20"))
MAX_JOB_SECONDS = float(os.environ.get("MAX_JOB_HOURS", "6")) * 3600
# Pages are unpacked to disk while they're read, about 20 MB each for a color scan
# at 300 dpi. Past the pod's own limit Kubernetes would evict it, so stop before.
MAX_SCRATCH = int(os.environ.get("MAX_SCRATCH_MB", "8192")) * 1024**2
KEEP_SECONDS = float(os.environ.get("KEEP_HOURS", "24")) * 3600

LANGS = set(
    subprocess.run(
        ["tesseract", "--list-langs"], capture_output=True, text=True, check=True
    ).stdout.split("\n")[1:]
) - {"", "osd"}

# mode: what to do with pages that already have text.
#   skip   leave them alone
#   redo   replace an old, bad OCR layer
#   force  turn every page into a picture and read it afresh
MODES = {"skip", "redo", "force"}


# OCRmyPDF's exit codes whose own message is terse or meant for its command line.
EXIT_CODES = {
    2: "OCRmyPDF can't read that PDF. It may be damaged.",
    8: "That PDF needs a password. Save a copy without one and send that.",
}


class Refused(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class Job:
    def __init__(self, name, args):
        self.id = secrets.token_urlsafe(16)
        self.name = name
        self.args = args
        self.dir = WORK / self.id
        self.state = "waiting"  # then working, then done, failed or cancelled
        self.error = ""
        self.created = time.time()
        self.started = self.ended = None
        self.process = None
        self.finished = threading.Event()

    @property
    def source(self):
        return self.dir / "in.pdf"

    @property
    def result(self):
        return self.dir / "out.pdf"


lock = threading.Condition()
jobs = {}
queue = []


def size_of(paths):
    total = 0
    for path in paths:
        try:
            total += path.stat().st_size
        except FileNotFoundError:
            pass
    return total


def options(query):
    """OCRmyPDF's arguments for a request. Only what's listed here gets through."""
    given = {key: values[-1] for key, values in parse_qs(query).items()}
    lang = given.pop("lang", DEFAULT_LANG).replace(" ", "+")  # a bare + arrives as a space
    mode = given.pop("mode", "skip")
    straighten = given.pop("straighten", "0")
    given.pop("name", None)
    if given:
        raise Refused(400, f"Unknown option: {', '.join(sorted(given))}. There are lang, mode and straighten.")
    if not set(lang.split("+")) <= LANGS:
        raise Refused(400, f"lang can use {', '.join(sorted(LANGS))}, joined with +.")
    if mode not in MODES:
        raise Refused(400, f"mode can be {', '.join(sorted(MODES))}.")
    if straighten not in {"0", "1"}:
        raise Refused(400, "straighten can be 0 or 1.")
    if straighten == "1" and mode == "redo":
        raise Refused(400, "straighten doesn't work with mode=redo. Use mode=force.")
    args = ["--language", lang, "--mode", mode]
    if straighten == "1":
        args += ["--rotate-pages", "--deskew"]
    return args


def stop(process):
    # OCRmyPDF starts tesseract as its own process, so stop the whole group.
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def reap():
    # A stopped OCRmyPDF leaves its tesseract to process 1, which is this one.
    try:
        while os.waitpid(-1, os.WNOHANG)[0]:
            pass
    except ChildProcessError:
        pass


def run(job):
    """Read one PDF. Returns what went wrong, or nothing."""
    scratch = job.dir / "tmp"
    scratch.mkdir()
    log = job.dir / "log"
    command = [
        # nice, so this server still answers while the CPU limit is used up.
        "sh", "-c", 'ulimit -v "$0" && exec nice -n 19 "$@"', str(JOB_MEMORY_KB),
        "ocrmypdf", "--quiet", "--jobs", "1", "--tesseract-timeout", "600",
        "--max-ocr-image-mpixels", "40", *job.args, str(job.source), str(job.result),
    ]
    with log.open("wb") as stderr:
        process = subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=stderr,
            env={**os.environ, "TMPDIR": str(scratch), "OMP_THREAD_LIMIT": "1"},
            start_new_session=True,
        )
    with lock:
        job.process = process
        if job.state == "cancelled":
            stop(process)
    too_much = ""
    while process.poll() is None:
        try:
            process.wait(10)
        except subprocess.TimeoutExpired:
            if time.time() - job.started > MAX_JOB_SECONDS:
                too_much = f"Stopped after {MAX_JOB_SECONDS / 3600:g} hours. Try it in smaller pieces."
            elif size_of(scratch.rglob("*")) > MAX_SCRATCH:
                too_much = "That needs more disk space than it may use here. Try it in smaller pieces."
            if too_much:
                stop(process)
    reap()
    if too_much:
        return too_much
    code = process.returncode
    if code == 0 and job.result.exists():
        return ""
    if code in EXIT_CODES:
        return EXIT_CODES[code]
    said = log.read_text(errors="replace").strip()
    said = said.replace(str(job.source), "the PDF").replace(str(job.dir), "")
    if "MemoryError" in said or (code == -signal.SIGKILL and not said):
        return "That needs more memory than it may use here, probably for one very large page."
    return said[-2000:] or f"OCRmyPDF stopped with exit code {code}."


def worker():
    while True:
        with lock:
            while not queue:
                lock.wait()
            job = queue.pop(0)
            job.state, job.started = "working", time.time()
        try:
            error = run(job)
        except Exception as problem:  # one bad PDF must not end the worker
            error = f"{type(problem).__name__}: {problem}"
        with lock:
            job.ended = time.time()
            if job.state != "cancelled":
                job.state, job.error = ("failed", error) if error else ("done", "")
            job.source.unlink(missing_ok=True)
            shutil.rmtree(job.dir / "tmp", ignore_errors=True)
            if job.state == "cancelled":
                forget(job)
            job.finished.set()
        # No file name: it can say more than belongs in a log.
        print(f"job={job.id[:6]} state={job.state} seconds={job.ended - job.started:.0f}", flush=True)


def forget(job):
    jobs.pop(job.id, None)
    shutil.rmtree(job.dir, ignore_errors=True)


def cancel(job):
    with lock:
        if job in queue:
            queue.remove(job)
            forget(job)
        elif job.state == "working":
            job.state = "cancelled"
            if job.process:
                stop(job.process)
        else:
            forget(job)


def sweeper():
    while True:
        time.sleep(300)
        with lock:
            for job in list(jobs.values()):
                if job.ended and time.time() - job.ended > KEEP_SECONDS:
                    forget(job)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 120  # seconds of silence before giving up on a sender

    def log_message(self, *_):
        pass

    def answer(self, status, body, kind="text/plain; charset=utf-8"):
        body = body if isinstance(body, bytes) else body.encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        if status >= 400:
            # The body may not have been read, so this connection can't be reused.
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def answer_json(self, status, value):
        self.answer(status, json.dumps(value) + "\n", "application/json")

    def answer_pdf(self, job):
        with job.result.open("rb") as pdf:
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Length", str(os.fstat(pdf.fileno()).st_size))
            self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(job.name, safe='')}")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command != "HEAD":
                shutil.copyfileobj(pdf, self.wfile, 1024**2)

    def chunks(self):
        """The request's body, whether it came with a length or in chunks."""
        def read(size):
            while size:
                data = self.rfile.read(min(size, 1024**2))
                if not data:
                    raise ConnectionError
                size -= len(data)
                yield data

        if "chunked" in self.headers.get("Transfer-Encoding", "").lower():
            try:
                while size := int(self.rfile.readline(100).split(b";")[0], 16):
                    yield from read(size)
                    self.rfile.readline(10)
                while self.rfile.readline(1000).strip():
                    pass
            except ValueError:
                raise ConnectionError from None
            return
        length = self.headers.get("Content-Length", "")
        if not length.isdecimal():
            raise Refused(411, "Send the PDF as the request's body.")
        if int(length) > MAX_UPLOAD:
            raise Refused(413, f"Over the limit of {MAX_UPLOAD // 1024**2} MB.")
        yield from read(int(length))

    def receive(self, name, query):
        """Save the PDF and put it in the queue."""
        args = options(query)
        if len(queue) >= MAX_QUEUE or size_of(WORK.glob("*/*.pdf")) > MAX_STORED:
            raise Refused(503, "Too much waiting already. Try again later.")
        stem = re.sub(r"[\x00-\x1f/\\]", "", name).removesuffix(".pdf").removesuffix(".PDF")
        job = Job(f"{stem[:150] or 'document'}-ocr.pdf", args)
        job.dir.mkdir()
        try:
            size = 0
            with job.source.open("wb") as file:
                for data in self.chunks():
                    size += len(data)
                    if size > MAX_UPLOAD:
                        raise Refused(413, f"Over the limit of {MAX_UPLOAD // 1024**2} MB.")
                    file.write(data)
            with job.source.open("rb") as file:
                if b"%PDF-" not in file.read(1024):
                    raise Refused(415, "That isn't a PDF.")
        except BaseException:
            shutil.rmtree(job.dir, ignore_errors=True)
            raise
        with lock:
            jobs[job.id] = job
            queue.append(job)
            lock.notify_all()
        return job

    def hung_up(self):
        readable, _, _ = select.select([self.connection], [], [], 0)
        try:
            return bool(readable) and not self.connection.recv(1, socket.MSG_PEEK)
        except OSError:
            return True

    def handle_request(self, act):
        try:
            try:
                act(urlsplit(self.path))
            except Refused as refusal:
                self.answer(refusal.status, f"{refusal}\n")
        except (ConnectionError, TimeoutError):  # they've gone
            self.close_connection = True

    def do_PUT(self):
        self.handle_request(self.put)

    def do_POST(self):
        self.handle_request(self.post)

    def do_GET(self):
        self.handle_request(self.get)

    do_HEAD = do_GET

    def put(self, url):
        job = self.receive(unquote(url.path).rsplit("/", 1)[-1], url.query)
        while not job.finished.wait(2):
            if self.hung_up():
                cancel(job)
                self.close_connection = True
                return
        try:
            if job.state == "done":
                self.answer_pdf(job)
            else:
                raise Refused(422, job.error)
        finally:
            with lock:
                forget(job)

    def post(self, url):
        if url.path != "/jobs":
            raise Refused(404, "Nothing here.")
        name = parse_qs(url.query).get("name", [""])[-1]
        self.answer_json(202, {"id": self.receive(name, url.query).id})

    def get(self, url):
        if url.path == "/healthz":
            return self.answer(200, "ok\n")
        if url.path == "/":
            return self.answer(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        match = re.fullmatch(r"/jobs/([\w-]+)(/pdf)?", url.path)
        with lock:
            job = jobs.get(match[1]) if match else None
            if not job:
                raise Refused(404, "Nothing here. Results are kept for a day, or until a restart.")
            if not match[2]:
                return self.answer_json(200, {
                    "name": job.name,
                    "state": job.state,
                    "ahead": queue.index(job) + 1 if job in queue else 0,
                    "seconds": round((job.ended or time.time()) - job.started) if job.started else 0,
                    "error": job.error,
                })
        if job.state != "done":
            raise Refused(409, "Not ready.")
        try:
            self.answer_pdf(job)
        except FileNotFoundError:
            raise Refused(404, "Nothing here any more.") from None


def main():
    # A restarted container finds the last one's files; nobody can ask for them now.
    for leftover in WORK.iterdir():
        if leftover.is_dir():
            shutil.rmtree(leftover, ignore_errors=True)
    for task in (worker, sweeper):
        threading.Thread(target=task, daemon=True).start()
    server = ThreadingHTTPServer(("", PORT), Handler)

    def quit_now(*_):
        for job in list(jobs.values()):
            if job.process and job.process.poll() is None:
                stop(job.process)
        os._exit(0)

    signal.signal(signal.SIGTERM, quit_now)
    print(f"listening on {PORT}, languages: {' '.join(sorted(LANGS))}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
