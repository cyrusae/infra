"""Asks Cyrus, on Discord, before a new version of Dot goes live.

Tekton calls this when a version is built and tested. It posts an rtfc card. If
he taps Release, it copies that version's image into the registry's `dot-release`
list, and Flux deploys the newest version on that list (infrastructure/image-updates).

It keeps nothing. The version is in the card's request ID, and the card's hash is
made from the images themselves, so an old card still works after a restart, and
only for exactly the images it was posted about.

This is deliberately not part of Dot. She can propose code, and approving that
merges it. What runs is decided here, with a login she never holds.

Standard library only: it runs from a ConfigMap in a plain Python image.
"""

import hashlib
import hmac
import json
import os
import re
import subprocess
import threading
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PARTS = ("gateway", "workbench", "obsidian", "search")
TAG = re.compile(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{7}")
MOST = 200_000  # bytes in a request

RELEASE = {"action": "release", "label": "Release it", "style": "success"}
LATER = {"action": "later", "label": "Not now", "style": "secondary"}

_releasing = threading.Lock()


class Problem(Exception):
    """Something to say on the card or to the caller."""


def registry() -> str:
    return os.environ.get("REGISTRY", "registry.dawnfire.casa")


def crane(*args: str) -> str:
    try:
        done = subprocess.run(["crane", *args], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Problem(f"the registry didn't answer ({type(e).__name__})") from e
    if done.returncode:
        raise Problem((done.stderr.strip().splitlines() or ["crane failed"])[-1][-200:])
    return done.stdout.strip()


def fingerprint(tag: str) -> str:
    """What's being approved: these four images, by content."""
    with ThreadPoolExecutor(len(PARTS)) as pool:
        digests = list(pool.map(lambda part: crane("digest", f"{registry()}/dot-{part}:{tag}"), PARTS))
    return hashlib.sha256("\n".join([tag, *digests]).encode()).hexdigest()


def released() -> list[str]:
    try:
        return sorted(t for t in crane("ls", f"{registry()}/dot-release").splitlines() if TAG.fullmatch(t))
    except Problem as e:
        if "NAME_UNKNOWN" in str(e):
            return []  # nothing has been released this way yet
        raise


def rtfc(method: str, path: str, body: dict) -> dict:
    request = urllib.request.Request(
        os.environ["RTFC_URL"].rstrip("/") + path, json.dumps(body).encode(), method=method,
        headers={"Authorization": f"Bearer {os.environ['RTFC_TOKEN']}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as answer:
            return json.loads(answer.read() or b"{}")
    except urllib.error.HTTPError as e:
        raise Problem(f"rtfc said {e.code}: {e.read()[:300].decode(errors='replace')}") from e
    except (OSError, ValueError) as e:
        raise Problem(f"couldn't reach rtfc ({type(e).__name__})") from e


def _line(text: str, most: int) -> str:
    return " ".join(str(text).split())[:most]


def ask(version: dict) -> str:
    """Post the card for a version that's built and tested."""
    tag = str(version["tag"])
    if not TAG.fullmatch(tag):
        raise ValueError("not a version")
    if tag in released():
        return f"{tag} is already released"
    changes = [c for c in version.get("changes", []) if c.get("title")]
    rows = [
        {"title": _line(c["title"], 80), "facts": [{"value": _line(c["commit"], 12), "role": "id"}, {"value": _line(c["author"], 40)}]}
        for c in changes[:10]
    ]
    facts = [
        {"label": "Version", "value": tag, "role": "id"},
        {"label": "Tests", "value": _line(version.get("tests") or "not run", 80)},
    ]
    if size := _line(version.get("size") or "", 80):
        facts.append({"label": "Changed", "value": size})
    since = str(version.get("since") or "")
    more = int(version.get("total") or len(changes)) - len(rows)
    title = f"Since {since}" if since else "Latest changes"
    sections = [{"provenance": "computed", "title": "Ready", "facts": facts}]
    if rows:
        sections.append({"provenance": "computed", "title": f"{title}, and {more} more" if more > 0 else title, "rows": rows})
    why = "Built from main and tested. Releasing restarts Dot, which cuts off anything she's in the middle of. Until then she keeps running the version she has."
    rtfc("POST", "/v1/asks", {
        "request_id": f"dot-{tag}",
        "content_hash": fingerprint(tag),
        "title": "🚀 A new version of Dot is ready",
        "requester": [{"label": "from", "value": "Tekton (app-builds)", "trust": "verified"}],
        "sections": sections,
        "why": [{"provenance": "ratified", "text": why}],
        "buttons": [RELEASE, LATER],
    })
    return f"asked about {tag}"


def _says(status: str, tone: str, detail: str | None = None, buttons: list | None = None) -> dict:
    outcome = {"status": status, "tone": tone, "buttons": buttons or []}
    return {**outcome, "detail": detail[:300]} if detail else outcome


def tapped(tap: dict) -> tuple[dict, str | None]:
    """What the card should say now, and the version to release if that's what he chose."""
    tag = str(tap["request_id"]).removeprefix("dot-")
    if not TAG.fullmatch(tag):
        raise ValueError("not one of these cards")
    if fingerprint(tag)[:12] != tap["hash_prefix"]:
        return _says("not released", "bad", "The images aren't the ones this card was about."), None
    done = released()
    if tag in done:
        return _says("released", "good", _progress(tag, done)), None
    if done and done[-1] > tag:
        return _says("out of date", "neutral", f"A newer version, {done[-1]}, was already released."), None
    if tap["action"] == "later":
        return _says("not released", "neutral", "Dot stays on the version she has. You can still release this one.", [RELEASE]), None
    if tap["action"] != "release":
        raise ValueError("unknown button")
    return _says("releasing", "pending"), tag


def _progress(tag: str, done: list[str]) -> str:
    if done[-1] == tag:
        return "Flux puts it in place within a few minutes. To go back: infrastructure/app-builds/dot/README.md."
    return f"A newer version, {done[-1]}, has been released since."


def release(tag: str, tap: dict) -> None:
    """Put a version on the released list, then say on the card how it went."""
    with _releasing:
        try:
            crane("copy", f"{registry()}/dot-gateway:{tag}", f"{registry()}/dot-release:{tag}")
            outcome = _says("released", "good", _progress(tag, released()))
        except Problem as e:
            outcome = _says("couldn't release", "bad", f"Nothing changed: {e}", [RELEASE])
        print(f"{tag}: {outcome['status']} {outcome.get('detail', '')}", flush=True)
        try:
            rtfc("PUT", f"/v1/messages/{tap['message_id']}/status", {
                **outcome, "channel_id": tap["channel_id"], "request_id": tap["request_id"], "content_hash": fingerprint(tag),
            })
        except Problem as e:
            print(f"{tag}: the card couldn't be updated: {e}", flush=True)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self._answer(200 if self.path == "/healthz" else 404, {"ok": self.path == "/healthz"})

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 < length <= MOST:
                return self._answer(413, {"error": "too much or nothing"})
            raw = self.rfile.read(length)
            if self.path == "/approvals/taps":
                expected = f"Bearer {os.environ['RTFC_TAP_TOKEN']}".encode()
                if not hmac.compare_digest((self.headers.get("Authorization") or "").encode(), expected):
                    return self._answer(401, {"error": "unknown token"})
                tap = json.loads(raw)
                outcome, tag = tapped(tap)
                self._answer(200, outcome)
                if tag:  # after answering: rtfc waits ten seconds at most
                    release(tag, tap)
            elif self.path == "/versions":
                # Only Tekton's asking step can reach this (release-gate.yaml).
                self._answer(200, {"said": ask(json.loads(raw))})
            else:
                self._answer(404, {"error": "no such place"})
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            self._answer(400, {"error": f"didn't make sense: {type(e).__name__}"})
        except Problem as e:
            print(f"problem: {e}", flush=True)
            self._answer(502, {"error": str(e)})

    def _answer(self, status: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        self.wfile.flush()

    def log_message(self, *_):  # the kubelet asks every few seconds
        pass


if __name__ == "__main__":
    for name in ("RTFC_URL", "RTFC_TOKEN", "RTFC_TAP_TOKEN"):
        if not os.environ.get(name):
            raise SystemExit(f"{name} is not set")
    ThreadingHTTPServer(("", int(os.environ.get("PORT", "8000"))), Handler).serve_forever()
